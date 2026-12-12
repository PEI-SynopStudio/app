import pytest

from app.core.config import (
    SUBTITLE_BOLD_FONT_FILE,
    SUBTITLE_BOTTOM_MARGIN_SHARE,
    SUBTITLE_FONT_DIR,
    SUBTITLE_FONT_FILE,
    SUBTITLE_SIDE_MARGIN_SHARE,
    CaptionStyle,
)
from app.services.video import captions
from app.services.video.captions import draw_cue

needs_font = pytest.mark.skipif(
    not all((SUBTITLE_FONT_DIR / name).exists() for name in (SUBTITLE_FONT_FILE, SUBTITLE_BOLD_FONT_FILE)),
    reason="DejaVu fonts not installed (fonts-dejavu-core)",
)
LANDSCAPE = (1920, 1080)
PORTRAIT = (1080, 1920)


@needs_font
def test_the_cue_is_centred_above_the_bottom_margin():
    width, height = LANDSCAPE

    image = draw_cue(["Bom dia."], width, height, CaptionStyle.CLASSIC)

    rows, columns, _ = image.pixels.shape
    assert abs(image.x + columns / 2 - width / 2) <= 1
    bottom = height - round(height * SUBTITLE_BOTTOM_MARGIN_SHARE)
    assert bottom - 2 <= image.y + rows <= bottom
    assert all(value % 2 == 0 for value in (image.x, image.y, rows, columns))


@needs_font
def test_a_second_line_goes_under_the_first():
    one = draw_cue(["Bom dia."], *LANDSCAPE, CaptionStyle.CLASSIC)
    two = draw_cue(["Bom dia.", "Em 2024."], *LANDSCAPE, CaptionStyle.CLASSIC)

    assert two.pixels.shape[0] > one.pixels.shape[0]
    assert two.y + two.pixels.shape[0] == one.y + one.pixels.shape[0]


@needs_font
def test_a_line_too_wide_makes_the_cue_smaller():
    width, height = PORTRAIT

    image = draw_cue(["M" * 42], width, height, CaptionStyle.BOLD)

    margin = round(width * SUBTITLE_SIDE_MARGIN_SHARE)
    assert image.pixels.shape[1] <= width - 2 * margin
    assert image.x >= margin


@needs_font
def test_a_cue_wider_than_a_tiny_frame_is_cut_to_it():
    image = draw_cue(["M" * 42, "M" * 42], 64, 64, CaptionStyle.CLASSIC)

    rows, columns, _ = image.pixels.shape
    assert image.x >= 0 and image.y >= 0
    assert image.x + columns <= 64 and image.y + rows <= 64


@needs_font
@pytest.mark.parametrize("style", list(CaptionStyle))
def test_every_style_draws_greys_with_their_alpha(style):
    pixels = draw_cue(["Bom dia."], *LANDSCAPE, style).pixels

    red, green, blue, alpha = (pixels[..., channel] for channel in range(4))
    assert alpha.max() > 0
    assert (red == green).all() and (green == blue).all()  # greys keep the frame's chroma neutral
    assert (red <= alpha).all()  # colour multiplied by alpha


@needs_font
def test_outside_its_text_a_classic_cue_is_transparent_and_a_boxed_one_is_a_white_box():
    classic = draw_cue(["Bom dia."], *LANDSCAPE, CaptionStyle.CLASSIC).pixels
    boxed = draw_cue(["Bom dia."], *LANDSCAPE, CaptionStyle.BOXED).pixels

    assert classic[0, 0].tolist() == [0, 0, 0, 0]
    assert classic[..., 0].max() == 255  # the white of the text
    assert boxed[0, 0].tolist() == [255, 255, 255, 255]
    assert boxed[..., 0].min() < 64  # the dark text on the box


@needs_font
def test_a_minimal_cue_lets_the_picture_show_through():
    pixels = draw_cue(["Bom dia."], *LANDSCAPE, CaptionStyle.MINIMAL).pixels

    assert 0 < pixels[..., 3].max() <= round(255 * 0.9)


def test_a_missing_font_is_reported(monkeypatch, tmp_path):
    monkeypatch.setattr(captions, "SUBTITLE_FONT_DIR", tmp_path)
    captions._font.cache_clear()

    with pytest.raises(FileNotFoundError):
        draw_cue(["Bom dia."], *LANDSCAPE, CaptionStyle.CLASSIC)