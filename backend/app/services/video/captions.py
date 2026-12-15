from dataclasses import dataclass
from functools import lru_cache
from typing import List, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.core.config import (
    ERROR_FILE_NOT_FOUND,
    EVEN_DIMENSION,
    SUBTITLE_BOLD_FONT_FILE,
    SUBTITLE_BOTTOM_MARGIN_SHARE,
    SUBTITLE_BOX_PADDING_X_SHARE,
    SUBTITLE_BOX_PADDING_Y_SHARE,
    SUBTITLE_FONT_CACHE_SIZE,
    SUBTITLE_FONT_DIR,
    SUBTITLE_FONT_FILE,
    SUBTITLE_FONT_HEIGHT_SHARE,
    SUBTITLE_FONT_WIDTH_SHARE,
    SUBTITLE_IMAGE_MODE,
    SUBTITLE_LINE_GAP_SHARE,
    SUBTITLE_LOOKS,
    SUBTITLE_MIN_FONT_SIZE,
    SUBTITLE_OPAQUE,
    SUBTITLE_PREMULTIPLIED_MODE,
    SUBTITLE_SIDE_MARGIN_SHARE,
    SUBTITLE_TEXT_ANCHOR,
    SUBTITLE_TRANSPARENT,
    CaptionStyle,
    SubtitleLook,
)


@dataclass(frozen=True)
class CueImage:
    """A cue drawn for frames of one size: its pixels and where their top-left corner goes in the frame."""

    pixels: np.ndarray  # height x width x 4, uint8 RGBA with the colour already multiplied by the alpha
    x: int
    y: int


@dataclass(frozen=True)
class _Line:
    text: str
    left: int  # left edge of the text's box from where it is drawn, outline included
    width: int


@dataclass(frozen=True)
class _Layout:
    size: int
    font: ImageFont.FreeTypeFont
    stroke: int
    pad_x: int
    pad_y: int
    line_height: int
    gap: int
    lines: List[_Line]

    @property
    def width(self) -> int:
        return max(line.width for line in self.lines) + 2 * self.pad_x

    @property
    def height(self) -> int:
        return len(self.lines) * self.line_height + (len(self.lines) - 1) * self.gap


# Draw one subtitle cue for frames of the given size, in the project's caption style.
# Source: MS2 FR17 (burned-in subtitles in the chosen style), FR15 (the cue's words, unchanged); T4.22 extra.
def draw_cue(lines: Sequence[str], width: int, height: int, style: CaptionStyle) -> CueImage:
    """Each line is centred above the bottom margin; a line too wide for the frame makes the whole cue smaller.

    The image, its size and its corner are even, so it lines up with the chroma of a yuv420p frame; a cue still
    too wide at the smallest size loses its sides. Raises FileNotFoundError when the font is missing.
    """
    look = SUBTITLE_LOOKS[style]
    max_width = width - 2 * round(width * SUBTITLE_SIDE_MARGIN_SHARE)
    size = max(
        SUBTITLE_MIN_FONT_SIZE,
        round(min(height * SUBTITLE_FONT_HEIGHT_SHARE, width * SUBTITLE_FONT_WIDTH_SHARE) * look.size_scale),
    )
    layout = _layout(lines, look, size)
    while layout.width > max_width and size > SUBTITLE_MIN_FONT_SIZE:
        size = max(SUBTITLE_MIN_FONT_SIZE, min(size - 1, size * max_width // layout.width))
        layout = _layout(lines, look, size)
    pixels = _draw(layout, look)
    x = _even_down((width - pixels.shape[1]) // 2)
    y = _even_down(height - round(height * SUBTITLE_BOTTOM_MARGIN_SHARE) - pixels.shape[0])
    return _place(pixels, x, y, width, height)


def _layout(lines: Sequence[str], look: SubtitleLook, size: int) -> _Layout:
    font = _font(look.bold, size)
    stroke = round(size * look.stroke_share)
    if look.box_grey is None:
        pad_x = pad_y = stroke  # room for the outline around the text
    else:
        pad_x, pad_y = round(size * SUBTITLE_BOX_PADDING_X_SHARE), round(size * SUBTITLE_BOX_PADDING_Y_SHARE)
    ascent, descent = font.getmetrics()
    measured = []
    for text in lines:
        left, _, right, _ = font.getbbox(text, stroke_width=stroke, anchor=SUBTITLE_TEXT_ANCHOR)
        measured.append(_Line(text=text, left=left, width=right - left))
    return _Layout(
        size=size,
        font=font,
        stroke=stroke,
        pad_x=pad_x,
        pad_y=pad_y,
        line_height=ascent + descent + 2 * pad_y,
        gap=round(size * SUBTITLE_LINE_GAP_SHARE),
        lines=measured,
    )


@lru_cache(maxsize=SUBTITLE_FONT_CACHE_SIZE)
def _font(bold: bool, size: int) -> ImageFont.FreeTypeFont:
    path = SUBTITLE_FONT_DIR / (SUBTITLE_BOLD_FONT_FILE if bold else SUBTITLE_FONT_FILE)
    if not path.exists():
        raise FileNotFoundError(ERROR_FILE_NOT_FOUND.format(path=path))
    return ImageFont.truetype(str(path), size)


def _draw(layout: _Layout, look: SubtitleLook) -> np.ndarray:
    """The cue on a transparent, even-sized image, its colour multiplied by its alpha and by the look's opacity."""
    width, height = _even_up(layout.width), _even_up(layout.height)
    image = Image.new(SUBTITLE_IMAGE_MODE, (width, height), SUBTITLE_TRANSPARENT)
    draw = ImageDraw.Draw(image)
    for index, line in enumerate(layout.lines):
        top = index * (layout.line_height + layout.gap)
        box_left = (width - line.width - 2 * layout.pad_x) // 2
        if look.box_grey is not None:
            draw.rectangle(
                (box_left, top, box_left + line.width + 2 * layout.pad_x - 1, top + layout.line_height - 1),
                fill=_colour(look.box_grey),
            )
        draw.text(
            (box_left + layout.pad_x - line.left, top + layout.pad_y),
            line.text,
            fill=_colour(look.text_grey),
            font=layout.font,
            anchor=SUBTITLE_TEXT_ANCHOR,
            stroke_width=layout.stroke,
            stroke_fill=_colour(look.stroke_grey),
        )
    pixels = np.asarray(image.convert(SUBTITLE_PREMULTIPLIED_MODE), dtype=np.float32)
    return np.rint(pixels * look.opacity).astype(np.uint8)


def _place(pixels: np.ndarray, x: int, y: int, width: int, height: int) -> CueImage:
    """The part of the image inside the frame."""
    left, top = max(0, -x), max(0, -y)
    x, y = max(0, x), max(0, y)
    inside = pixels[top:, left:][: height - y, : width - x]
    return CueImage(pixels=np.ascontiguousarray(inside), x=x, y=y)


def _colour(grey: int) -> Tuple[int, int, int, int]:
    return grey, grey, grey, SUBTITLE_OPAQUE


def _even_up(value: int) -> int:
    return value + value % EVEN_DIMENSION


def _even_down(value: int) -> int:
    return value - value % EVEN_DIMENSION