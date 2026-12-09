import math
from collections import deque
from contextlib import ExitStack
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Callable, Iterator, List, Optional, Sequence, Tuple, Union

import av
import numpy as np
from av.audio.frame import AudioFrame
from av.video.frame import PictureType, VideoFrame
from pydantic import BaseModel

from app.core.config import (
    CONTAINERS_WITHOUT_PRESENTATION_TIMES,
    ERROR_FILE_NOT_FOUND,
    ERROR_NO_AUDIO_STREAM,
    ERROR_NO_VIDEO_STREAM,
    ERROR_RENDER_FAILED,
    ERROR_RENDER_NO_VIDEO_FRAMES,
    ERROR_RENDER_PART_OUTSIDE_SOURCE,
    EVEN_DIMENSION,
    MEDIA_WRITE_MODE,
    PROGRESS_MAX,
    RENDER_AUDIO_BITRATE,
    RENDER_AUDIO_CODEC,
    RENDER_AUDIO_FADE_SECONDS,
    RENDER_AUDIO_LAYOUT,
    RENDER_AUDIO_SAMPLE_RATE,
    RENDER_CENTRE_DIVISOR,
    RENDER_CONTAINER,
    RENDER_CROP_ARGS,
    RENDER_CROP_FILTER,
    RENDER_DEFAULT_FRAME_RATE,
    RENDER_FORMAT_FILTER,
    RENDER_FRAME_RATE_MAX_DENOMINATOR,
    RENDER_KEYFRAME_INTERVAL_SECONDS,
    RENDER_MAX_FRAME_RATE,
    RENDER_MUXER_OPTIONS,
    RENDER_PIXEL_FORMAT,
    RENDER_SAR_FILTER,
    RENDER_SCALE_ARGS,
    RENDER_SCALE_FILTER,
    RENDER_SEEK_MARGIN_GROWTH,
    RENDER_SEEK_MARGIN_SECONDS,
    RENDER_SINK_FILTER,
    RENDER_SQUARE_PIXELS,
    RENDER_VIDEO_CODEC,
    RENDER_VIDEO_OPTIONS,
    RENDER_WORK_AUDIO_DTYPE,
    RENDER_WORK_AUDIO_FORMAT,
    AspectRatioEnum,
    JobErrorCodeEnum,
)
from app.core.exceptions import MediaRejectedError
from app.schemas.render import RenderPart
from app.services.video.ingestion import ProgressCallback

Frame = Union[VideoFrame, AudioFrame]


class RenderTarget(BaseModel):
    aspect_ratio: AspectRatioEnum
    width: int
    height: int
    path: Path


class RenderResult(BaseModel):
    frame_rate: float
    duration_seconds: float
    part_starts: List[float]  # where each part starts in the clip, in seconds


# Hook for burned-in subtitles (T4.22): gets each scaled frame with its time in the clip and returns the frame to
# encode. It must not draw on the frame it gets: that frame is encoded again while the source holds its picture.
FrameDecorator = Callable[[VideoFrame, float, RenderTarget], VideoFrame]


@dataclass(frozen=True)
class _Part:
    first_sample: int  # source samples from the start of its first audio stream; end_sample is exclusive
    end_sample: int
    output_sample: int  # where the part starts in the clip
    first_frame: int  # output frames of the part: first_frame <= n < end_frame
    end_frame: int

    @property
    def size(self) -> int:
        return self.end_sample - self.first_sample


# Cut the parts of the source and join them into one H.264/AAC MP4 per target, decoding the source once.
# Source: MS2 FR17 (cuts; 16:9 and 9:16 by centre crop in the MVP); FR11 and NFR Accuracy (source intervals, ±100 ms).
def render_clip(
    source_path: Path,
    parts: Sequence[RenderPart],
    targets: Sequence[RenderTarget],
    on_progress: Optional[ProgressCallback] = None,
    decorate: Optional[FrameDecorator] = None,
) -> RenderResult:
    """`parts` are in seconds of the source from the start of its first audio stream, the time 0 of its transcript.

    Audio is cut to the sample with a short fade at both ends of every part; output frame n shows the source frame
    on screen at its time, so the video keeps a constant rate and never drifts from the audio.
    Raises ValueError when a part starts after the end of the source.
    """
    if not source_path.exists():
        raise FileNotFoundError(ERROR_FILE_NOT_FOUND.format(path=source_path))

    try:
        with av.open(str(source_path)) as source:
            video_in, audio_in = _streams(source)
            origin = _origin(source, audio_in)
            _check_parts(source, origin, parts)
            sample_rate = audio_in.codec_context.sample_rate
            frame_rate = _frame_rate(video_in)
            plan = _plan(parts, sample_rate, frame_rate)
            with ExitStack() as stack:
                outputs = [_Output(stack, target, video_in, frame_rate) for target in targets]
                video = _VideoWriter(outputs, frame_rate, plan[-1].end_frame, on_progress, decorate)
                audio = _AudioWriter(outputs, sample_rate)
                for part in plan:
                    _cut(source, video_in, audio_in, origin, part, video, audio)
                for output in outputs:
                    output.flush()
    except av.FFmpegError as exc:
        raise RuntimeError(ERROR_RENDER_FAILED.format(details=exc)) from exc

    return RenderResult(
        frame_rate=float(frame_rate),
        duration_seconds=float(Fraction(plan[-1].output_sample + plan[-1].size, sample_rate)),
        part_starts=[float(Fraction(part.output_sample, sample_rate)) for part in plan],
    )


def _streams(source: av.container.InputContainer) -> Tuple[av.VideoStream, av.AudioStream]:
    if not source.streams.video:
        raise MediaRejectedError(JobErrorCodeEnum.UNSUPPORTED_FORMAT, ERROR_NO_VIDEO_STREAM)
    if not source.streams.audio:
        raise MediaRejectedError(JobErrorCodeEnum.NO_AUDIO_TRACK, ERROR_NO_AUDIO_STREAM)
    return source.streams.video[0], source.streams.audio[0]


def _origin(source: av.container.InputContainer, audio_in: av.AudioStream) -> Fraction:
    """Time 0 of the transcript: the WAV it was made from starts with the first audio stream."""
    if audio_in.start_time is not None:
        return audio_in.start_time * audio_in.time_base
    return Fraction(source.start_time or 0, av.time_base)


def _check_parts(source: av.container.InputContainer, origin: Fraction, parts: Sequence[RenderPart]) -> None:
    if not source.duration:
        return
    end = Fraction(source.start_time or 0, av.time_base) + Fraction(source.duration, av.time_base) - origin
    for part in parts:
        if part.start >= end:
            raise ValueError(ERROR_RENDER_PART_OUTSIDE_SOURCE.format(start=part.start, end=float(end)))


def _frame_rate(video_in: av.VideoStream) -> Fraction:
    rate = video_in.average_rate or video_in.guessed_rate
    if not rate:
        return Fraction(RENDER_DEFAULT_FRAME_RATE)
    return min(Fraction(rate).limit_denominator(RENDER_FRAME_RATE_MAX_DENOMINATOR), Fraction(RENDER_MAX_FRAME_RATE))


def _plan(parts: Sequence[RenderPart], sample_rate: int, frame_rate: Fraction) -> List[_Part]:
    """Part lengths come from whole audio samples, and the video frames follow them, so nothing drifts."""
    planned, output = [], 0
    for part in parts:
        first, end = round(part.start * sample_rate), round(part.end * sample_rate)
        planned.append(_Part(
            first_sample=first,
            end_sample=end,
            output_sample=output,
            first_frame=math.ceil(Fraction(output, sample_rate) * frame_rate),
            end_frame=math.ceil(Fraction(output + end - first, sample_rate) * frame_rate),
        ))
        output += end - first
    return planned


def _cut(
    source: av.container.InputContainer,
    video_in: av.VideoStream,
    audio_in: av.AudioStream,
    origin: Fraction,
    part: _Part,
    video: "_VideoWriter",
    audio: "_AudioWriter",
) -> None:
    """Reads only from just before the part until both streams have passed its end."""
    video_cut = _VideoCut(part, video, origin, audio.sample_rate)
    audio_cut = _AudioCut(part, audio, origin)
    frames = _frames_from(source, video_in, audio_in, origin, Fraction(part.first_sample, audio.sample_rate))
    try:
        for frame in frames:
            (video_cut if isinstance(frame, VideoFrame) else audio_cut).add(frame)
            if video_cut.done and audio_cut.done:
                break
    finally:
        frames.close()
    video_cut.finish()
    audio_cut.finish()


_STREAM_KINDS = (VideoFrame, AudioFrame)


def _frames_from(
    source: av.container.InputContainer,
    video_in: av.VideoStream,
    audio_in: av.AudioStream,
    origin: Fraction,
    start: Fraction,
) -> Iterator[Frame]:
    """Decoded frames of both streams, from a seek point where each stream starts at or before `start`.

    The keyframe found by the seek can leave the other stream starting later; then it seeks further back.
    """
    margin = Fraction(RENDER_SEEK_MARGIN_SECONDS)
    while True:
        frames = _decode(source, video_in, audio_in, origin + max(start - margin, 0))
        head, first_times = [], {}
        for frame in frames:
            head.append(frame)
            first_times.setdefault(type(frame), _time(frame, origin))
            if len(first_times) == len(_STREAM_KINDS):
                break
        if all(time <= start for time in first_times.values()) or margin >= start:
            try:
                yield from head
                yield from frames
            finally:
                frames.close()
            return
        frames.close()
        margin *= RENDER_SEEK_MARGIN_GROWTH


def _decode(
    source: av.container.InputContainer, video_in: av.VideoStream, audio_in: av.AudioStream, seconds: Fraction
) -> Iterator[Frame]:
    """Seeks to the keyframe at or before `seconds` (the decoders are flushed) and decodes both streams."""
    source.seek(round(seconds * av.time_base), backward=True)
    # Without presentation times frames come out in display order with shuffled timestamps (see the proxy).
    decode_times = deque() if source.format.name in CONTAINERS_WITHOUT_PRESENTATION_TIMES else None
    for packet in source.demux(video_in, audio_in):
        is_video = packet.stream.index == video_in.index
        if decode_times is not None and is_video and packet.size:
            decode_times.append(packet.dts)
        for frame in packet.decode():
            if decode_times is not None and is_video:
                frame.pts = decode_times.popleft()
            if frame.pts is not None:
                yield frame


def _time(frame: Frame, origin: Fraction) -> Fraction:
    """Exact time of a frame in the transcript's seconds; fractions keep frame and sample comparisons exact."""
    return frame.pts * frame.time_base - origin


class _VideoCut:
    """Output frame n shows the last source frame that starts at or before its time in the source."""

    def __init__(self, part: _Part, writer: "_VideoWriter", origin: Fraction, sample_rate: int) -> None:
        self._part, self._writer, self._origin = part, writer, origin
        self._shift = Fraction(part.first_sample - part.output_sample, sample_rate)
        self._next = part.first_frame
        self._shown: Optional[VideoFrame] = None

    @property
    def done(self) -> bool:
        return self._next >= self._part.end_frame

    def add(self, frame: VideoFrame) -> None:
        time = _time(frame, self._origin)
        while not self.done and self._shift + self._next / self._writer.frame_rate < time:
            self._writer.write(frame if self._shown is None else self._shown, self._next)
            self._next += 1
        self._shown = frame

    def finish(self) -> None:
        """At the end of the source the last frame stays on screen until the part ends."""
        if self._shown is None and not self.done:
            raise ValueError(ERROR_RENDER_NO_VIDEO_FRAMES.format(start=float(self._shift)))
        while not self.done:
            self._writer.write(self._shown, self._next)
            self._next += 1


class _AudioCut:
    """Keeps the samples of the part, placed by counting from the first decoded frame; silence fills any hole."""

    def __init__(self, part: _Part, writer: "_AudioWriter", origin: Fraction) -> None:
        self._part, self._writer, self._origin = part, writer, origin
        self._resampler = av.AudioResampler(
            format=RENDER_WORK_AUDIO_FORMAT, layout=RENDER_AUDIO_LAYOUT, rate=writer.sample_rate
        )
        # Counted, not read from each frame: AVI timestamps are too coarse for sample positions.
        self._position: Optional[int] = None
        self._written = 0

    @property
    def done(self) -> bool:
        return self._written >= self._part.size

    def add(self, frame: AudioFrame) -> None:
        if self._position is None:
            self._position = round(_time(frame, self._origin) * self._writer.sample_rate)
        for converted in self._resampler.resample(frame):
            self._keep(converted.to_ndarray(), self._position)
            self._position += converted.samples

    def finish(self) -> None:
        """A source that ends early leaves silence, so audio and video keep the same length."""
        self._writer.silence(self._part.size - self._written, self._written, self._part.size)
        self._written = self._part.size

    def _keep(self, samples: np.ndarray, start: int) -> None:
        wanted = self._part.first_sample + self._written
        end = min(start + samples.shape[1], self._part.end_sample)
        if start > wanted:
            gap = min(start, self._part.end_sample) - wanted
            self._writer.silence(gap, self._written, self._part.size)
            self._written, wanted = self._written + gap, wanted + gap
        if end > wanted:
            self._writer.write(samples[:, wanted - start:end - start], self._written, self._part.size)
            self._written += end - wanted


class _AudioWriter:
    """Joins the parts into one continuous stream; each encoder converts it to its own rate and frame size."""

    def __init__(self, outputs: List["_Output"], sample_rate: int) -> None:
        self._outputs, self.sample_rate = outputs, sample_rate
        self._fade = round(RENDER_AUDIO_FADE_SECONDS * sample_rate)
        self._channels = av.AudioLayout(RENDER_AUDIO_LAYOUT).nb_channels
        self._pts = 0

    def silence(self, count: int, offset: int, size: int) -> None:
        if count > 0:
            self.write(np.zeros((self._channels, count), dtype=RENDER_WORK_AUDIO_DTYPE), offset, size)

    def write(self, samples: np.ndarray, offset: int, size: int) -> None:
        """`offset` is where the samples are in their part of `size` samples; both ends of the part fade."""
        index = np.arange(offset, offset + samples.shape[1])
        gain = np.clip(np.minimum(index, size - 1 - index) / self._fade, 0, 1)
        frame = AudioFrame.from_ndarray(
            (samples * gain).astype(RENDER_WORK_AUDIO_DTYPE), format=RENDER_WORK_AUDIO_FORMAT, layout=RENDER_AUDIO_LAYOUT
        )
        frame.sample_rate, frame.pts, frame.time_base = self.sample_rate, self._pts, Fraction(1, self.sample_rate)
        self._pts += frame.samples
        for output in self._outputs:
            output.container.mux(output.audio.encode(frame))


class _VideoWriter:
    def __init__(
        self,
        outputs: List["_Output"],
        frame_rate: Fraction,
        total_frames: int,
        on_progress: Optional[ProgressCallback],
        decorate: Optional[FrameDecorator],
    ) -> None:
        self._outputs, self.frame_rate, self._total = outputs, frame_rate, total_frames
        self._on_progress, self._decorate = on_progress, decorate
        self._source: Optional[VideoFrame] = None
        self._scaled: List[VideoFrame] = []

    def write(self, frame: VideoFrame, number: int) -> None:
        """A source frame shown in several output frames is scaled once."""
        if frame is not self._source:
            self._source, self._scaled = frame, [output.scale(frame) for output in self._outputs]
        for output, scaled in zip(self._outputs, self._scaled):
            if self._decorate is not None:
                scaled = self._decorate(scaled, float(number / self.frame_rate), output.target)
            scaled.pts, scaled.time_base = number, 1 / self.frame_rate
            output.container.mux(output.video.encode(scaled))
        if self._on_progress is not None:
            self._on_progress(PROGRESS_MAX * (number + 1) / self._total)


class _Output:
    def __init__(self, stack: ExitStack, target: RenderTarget, video_in: av.VideoStream, frame_rate: Fraction) -> None:
        target.path.parent.mkdir(parents=True, exist_ok=True)
        self.target = target
        self.container = stack.enter_context(
            av.open(str(target.path), MEDIA_WRITE_MODE, format=RENDER_CONTAINER, options=RENDER_MUXER_OPTIONS)
        )
        self.video = self.container.add_stream(RENDER_VIDEO_CODEC, rate=frame_rate)
        self.video.width, self.video.height, self.video.pix_fmt = target.width, target.height, RENDER_PIXEL_FORMAT
        self.video.options = dict(RENDER_VIDEO_OPTIONS)
        self.video.codec_context.time_base = 1 / frame_rate
        self.video.codec_context.gop_size = round(frame_rate * RENDER_KEYFRAME_INTERVAL_SECONDS)
        self.audio = self.container.add_stream(
            RENDER_AUDIO_CODEC, rate=RENDER_AUDIO_SAMPLE_RATE, layout=RENDER_AUDIO_LAYOUT
        )
        self.audio.bit_rate = RENDER_AUDIO_BITRATE
        self._graph = _scaler(video_in, target)

    def scale(self, frame: VideoFrame) -> VideoFrame:
        self._graph.vpush(frame)
        scaled = self._graph.vpull()
        # A frame the filters pass through untouched keeps its source type, which would force a keyframe.
        scaled.pict_type = PictureType.NONE
        return scaled

    def flush(self) -> None:
        self.container.mux(self.video.encode(None))
        self.container.mux(self.audio.encode(None))


def _scaler(video_in: av.VideoStream, target: RenderTarget) -> av.filter.Graph:
    """Filter graph: centre crop to the target's shape, scale to its size, square pixels, encoder pixel format."""
    codec = video_in.codec_context
    width, height, x, y = _centre_crop(codec.width, codec.height, video_in.sample_aspect_ratio, target)
    graph = av.filter.Graph()
    graph.link_nodes(
        graph.add_buffer(template=video_in),
        graph.add(RENDER_CROP_FILTER, RENDER_CROP_ARGS.format(width=width, height=height, x=x, y=y)),
        graph.add(RENDER_SCALE_FILTER, RENDER_SCALE_ARGS.format(width=target.width, height=target.height)),
        graph.add(RENDER_SAR_FILTER, RENDER_SQUARE_PIXELS),
        graph.add(RENDER_FORMAT_FILTER, RENDER_PIXEL_FORMAT),
        graph.add(RENDER_SINK_FILTER),
    ).configure()
    return graph


def _centre_crop(
    width: int, height: int, sample_aspect_ratio: Optional[Fraction], target: RenderTarget
) -> Tuple[int, int, int, int]:
    """The largest centred area with the target's shape on screen, in source pixels: width, height, x, y."""
    pixel = Fraction(sample_aspect_ratio) if sample_aspect_ratio else Fraction(1)
    shape = Fraction(target.width, target.height)
    if width * pixel / height > shape:
        crop_width, crop_height = round(height * shape / pixel), height
    else:
        crop_width, crop_height = width, round(width * pixel / shape)
    crop_width -= crop_width % EVEN_DIMENSION
    crop_height -= crop_height % EVEN_DIMENSION
    return (
        crop_width,
        crop_height,
        (width - crop_width) // RENDER_CENTRE_DIVISOR,
        (height - crop_height) // RENDER_CENTRE_DIVISOR,
    )
