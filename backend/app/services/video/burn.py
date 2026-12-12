from bisect import bisect_right
from dataclasses import dataclass
from typing import Dict, Optional, Sequence, Tuple

import numpy as np
from av.video.frame import VideoFrame

from app.core.config import (
    RENDER_PIXEL_FORMAT,
    SUBTITLE_CHROMA_SUBSAMPLING,
    SUBTITLE_LUMA_BLACK,
    SUBTITLE_LUMA_RANGE,
    SUBTITLE_NEUTRAL_CHROMA,
    SUBTITLE_OPAQUE,
    CaptionStyle,
)
from app.schemas.subtitles import SubtitleCue
from app.services.video.captions import CueImage, draw_cue
from app.services.video.render import RenderTarget


@dataclass(frozen=True)
class _CuePlanes:
    """A cue ready to blend into yuv420p frames of one size."""

    x: int
    y: int
    luma: np.ndarray  # rows x columns: the cue's luma, already multiplied by its alpha
    alpha: np.ndarray  # rows x columns, 0 to 1: how much of the picture the cue hides
    chroma_alpha: np.ndarray  # rows/2 x columns/2: the mean alpha of the pixels of each chroma sample


# Burn subtitles into the rendered frames: each cue is drawn once per frame size and blended into the frames it covers.
# Source: MS2 FR17 (burned-in subtitles in the chosen style), FR15 (the cues' words, unchanged); T4.22 extra.
class SubtitleBurner:
    """A FrameDecorator for render_clip: `cues` are timed from the start of the clip, as build_cues makes them.

    Frames are yuv420p (RENDER_PIXEL_FORMAT). A frame outside every cue is returned as it is; a frame inside one is
    returned as a new frame, and the frame it got is never changed (render_clip may encode it again). Frames come in
    time order, so only the current cue is kept for each frame size.
    """

    def __init__(self, cues: Sequence[SubtitleCue], style: CaptionStyle) -> None:
        self._cues = sorted(cues, key=lambda cue: cue.start)
        self._starts = [cue.start for cue in self._cues]
        self._style = style
        self._current: Dict[Tuple[int, int], Tuple[int, Optional[_CuePlanes]]] = {}

    def __call__(self, frame: VideoFrame, clip_seconds: float, target: RenderTarget) -> VideoFrame:
        index = bisect_right(self._starts, clip_seconds) - 1
        if index < 0 or clip_seconds >= self._cues[index].end:
            return frame
        size = (frame.width, frame.height)
        if size not in self._current or self._current[size][0] != index:
            image = draw_cue(self._cues[index].lines, frame.width, frame.height, self._style)
            self._current[size] = (index, _planes(image))
        planes = self._current[size][1]
        return frame if planes is None else _blend(frame, planes)


def _planes(image: CueImage) -> Optional[_CuePlanes]:
    """None for a cue with nothing inside the frame."""
    rows, columns, _ = image.pixels.shape
    if rows == 0 or columns == 0:
        return None
    pixels = image.pixels.astype(np.float32) / SUBTITLE_OPAQUE
    alpha = pixels[..., 3]
    step = SUBTITLE_CHROMA_SUBSAMPLING
    return _CuePlanes(
        x=image.x,
        y=image.y,
        # The colour is a grey multiplied by alpha: its limited-range luma is alpha * black + grey * range.
        luma=alpha * SUBTITLE_LUMA_BLACK + pixels[..., 0] * SUBTITLE_LUMA_RANGE,
        alpha=alpha,
        chroma_alpha=alpha.reshape(rows // step, step, columns // step, step).mean(axis=(1, 3)),
    )


def _blend(frame: VideoFrame, planes: _CuePlanes) -> VideoFrame:
    """A copy of the frame with the cue over it; greys turn the chroma it covers towards neutral."""
    width, height, step = frame.width, frame.height, SUBTITLE_CHROMA_SUBSAMPLING
    data = frame.to_ndarray()  # a copy: the luma plane, then both chroma planes, in rows of `width` bytes
    rows, columns = planes.alpha.shape
    luma = data[planes.y:planes.y + rows, planes.x:planes.x + columns]
    luma[:] = np.rint(luma * (1 - planes.alpha) + planes.luma)
    chroma = data[height:].reshape(-1)
    chroma_size = (height // step) * (width // step)
    x, y = planes.x // step, planes.y // step
    for start in (0, chroma_size):
        plane = chroma[start:start + chroma_size].reshape(height // step, width // step)
        region = plane[y:y + rows // step, x:x + columns // step]
        region[:] = np.rint(region * (1 - planes.chroma_alpha) + SUBTITLE_NEUTRAL_CHROMA * planes.chroma_alpha)
    return VideoFrame.from_ndarray(data, format=RENDER_PIXEL_FORMAT)