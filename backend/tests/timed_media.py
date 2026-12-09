"""Synthetic videos whose content tells the time, for the render tests (T4.21).

Each frame shows its own number in binary, as horizontal black and white bands that survive both crops and the
compression; the audio has a short beep every half second. Reading them back gives the source time of every output
frame and beep.
"""
import math
from fractions import Fraction
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import av
import numpy as np

FRAME_RATE = 25
SAMPLE_RATE = 48000
LAYOUT = "stereo"
BANDS = 10
BAND_MARGIN = 2  # rows skipped at the edges of a band, where scaling blurs them
WHITE = 255
THRESHOLD = 128
BEEP_PERIOD, BEEP_OFFSET, BEEP_SECONDS, BEEP_FREQUENCY = 0.5, 0.25, 0.02, 1000
AMPLITUDE = 0.5
LOUD = 0.1  # a sample louder than this belongs to a beep
BEEP_GAP = 0.1  # loud samples closer than this belong to the same beep
TONE_FREQUENCY = 440
THIRD_COLOURS = ((255, 0, 0), (0, 255, 0), (0, 0, 255))
INTEGER_FORMATS = {"s16": (np.int16, 32767), "s32": (np.int32, 2**31 - 1)}
EPSILON = 1e-9


def write_timed_video(
    path: Path,
    seconds: int,
    video_codec: str = "h264",
    audio_codec: str = "aac",
    *,
    width: int = 320,
    height: int = 180,
    gop_size: int = 50,
    frame_times_ms: Optional[Sequence[int]] = None,
    tone: bool = False,
    thirds: bool = False,
) -> Path:
    """`gop_size` 50 puts a keyframe every 2 s, so most cuts land in the middle of a group of pictures.

    With `tone` the audio is a continuous 440 Hz sine instead of beeps; with `thirds` the picture is three vertical
    stripes (red, green, blue) instead of the frame number.
    """
    with av.open(str(path), "w") as container:
        video = container.add_stream(video_codec, rate=FRAME_RATE)
        video.width, video.height, video.pix_fmt = width, height, "yuv420p"
        video.codec_context.gop_size = gop_size
        audio = container.add_stream(audio_codec, rate=SAMPLE_RATE, layout=LAYOUT)
        time_base = Fraction(1, 1000) if frame_times_ms is not None else Fraction(1, FRAME_RATE)
        video.codec_context.time_base = time_base
        times = frame_times_ms if frame_times_ms is not None else range(seconds * FRAME_RATE)
        for number, pts in enumerate(times):
            picture = _thirds(width, height) if thirds else _bands(number, width, height)
            frame = av.VideoFrame.from_ndarray(picture, format="rgb24")
            frame.pts, frame.time_base = pts, time_base
            container.mux(video.encode(frame))
        container.mux(video.encode(None))
        _write_audio(container, audio, _tone(seconds) if tone else _beeps(seconds))
    return path


def _bands(number: int, width: int, height: int) -> np.ndarray:
    picture = np.zeros((height, width, 3), dtype=np.uint8)
    for band in range(BANDS):
        if number >> band & 1:
            picture[band * height // BANDS:(band + 1) * height // BANDS] = WHITE
    return picture


def _thirds(width: int, height: int) -> np.ndarray:
    picture = np.zeros((height, width, 3), dtype=np.uint8)
    for third, colour in enumerate(THIRD_COLOURS):
        picture[:, third * width // 3:(third + 1) * width // 3] = colour
    return picture


def _beeps(seconds: int) -> np.ndarray:
    time = np.arange(seconds * SAMPLE_RATE) / SAMPLE_RATE
    signal = np.zeros(len(time), dtype=np.float32)
    beep = (time - BEEP_OFFSET) % BEEP_PERIOD < BEEP_SECONDS
    signal[beep] = AMPLITUDE * np.sin(2 * np.pi * BEEP_FREQUENCY * time[beep])
    return signal


def _tone(seconds: int) -> np.ndarray:
    time = np.arange(seconds * SAMPLE_RATE) / SAMPLE_RATE
    return (AMPLITUDE * np.sin(2 * np.pi * TONE_FREQUENCY * time)).astype(np.float32)


def _write_audio(container, audio, signal: np.ndarray) -> None:
    sample_format = audio.codec_context.format
    size = audio.codec_context.frame_size or 1024
    dtype, scale = INTEGER_FORMATS.get(sample_format.name.rstrip("p"), (np.float32, 1))
    for start in range(0, len(signal) - size + 1, size):
        chunk = signal[start:start + size]
        planes = np.stack([chunk, chunk])
        if not sample_format.is_planar:
            planes = planes.T.reshape(1, -1)
        frame = av.AudioFrame.from_ndarray((planes * scale).astype(dtype), format=sample_format.name, layout=LAYOUT)
        frame.sample_rate, frame.pts = SAMPLE_RATE, start
        container.mux(audio.encode(frame))
    container.mux(audio.encode(None))


def frame_numbers(path: Path) -> List[Tuple[float, int]]:
    """Time of each frame of a rendered file and the number of the source frame it shows."""
    with av.open(str(path)) as container:
        return [(float(frame.time), _number(frame.to_ndarray(format="gray"))) for frame in container.decode(video=0)]


def _number(gray: np.ndarray) -> int:
    rows, number = gray.shape[0], 0
    for band in range(BANDS):
        if gray[band * rows // BANDS + BAND_MARGIN:(band + 1) * rows // BANDS - BAND_MARGIN].mean() > THRESHOLD:
            number |= 1 << band
    return number


def audio_samples(path: Path) -> Tuple[np.ndarray, float]:
    """The first channel of a file's audio and the time of its first sample."""
    with av.open(str(path)) as container:
        frames = list(container.decode(audio=0))
    return np.concatenate([frame.to_ndarray()[0] for frame in frames]), float(frames[0].time)


def beep_times(path: Path) -> List[float]:
    samples, start = audio_samples(path)
    times, last = [], -math.inf
    for index in np.flatnonzero(np.abs(samples) > LOUD):
        time = start + index / SAMPLE_RATE
        if time - last > BEEP_GAP:
            times.append(time)
        last = time
    return times


def expected_beeps(parts: Sequence[Tuple[float, float]], part_starts: Sequence[float]) -> List[float]:
    """Clip times of the beeps that start inside the parts."""
    times = []
    for (start, end), output_start in zip(parts, part_starts):
        beep = BEEP_OFFSET + math.ceil((start - BEEP_OFFSET) / BEEP_PERIOD - EPSILON) * BEEP_PERIOD
        while beep < end:
            times.append(output_start + beep - start)
            beep += BEEP_PERIOD
    return times


def source_time(parts: Sequence[Tuple[float, float]], part_starts: Sequence[float], clip_time: float) -> float:
    for (start, end), output_start in zip(parts, part_starts):
        if clip_time < output_start + end - start - EPSILON:
            return start + clip_time - output_start
    raise ValueError(clip_time)


def shown_number(time: float, frame_times: Optional[Sequence[float]] = None) -> int:
    """Number of the source frame on screen at `time`: the last one that starts at or before it."""
    if frame_times is None:
        return math.floor(time * FRAME_RATE + EPSILON)
    return max(number for number, start in enumerate(frame_times) if start <= time + EPSILON)


def colours(path: Path) -> np.ndarray:
    """The first frame of a file as an RGB array."""
    with av.open(str(path)) as container:
        return next(container.decode(video=0)).to_ndarray(format="rgb24")
