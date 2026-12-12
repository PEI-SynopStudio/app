import av
import numpy as np
import pytest
from av.video.frame import VideoFrame

from app.core.config import (
    RENDER_PIXEL_FORMAT,
    SUBTITLE_BOLD_FONT_FILE,
    SUBTITLE_FONT_DIR,
    SUBTITLE_FONT_FILE,
    AspectRatioEnum,
    CaptionStyle,
)
from app.schemas.render import RenderPart
from app.schemas.subtitles import SubtitleCue
from app.services.video.burn import SubtitleBurner
from app.services.video.captions import draw_cue
from app.services.video.render import RenderTarget, render_clip
from timed_media import FRAME_RATE, write_timed_video

pytestmark = pytest.mark.skipif(
    not all((SUBTITLE_FONT_DIR / name).exists() for name in (SUBTITLE_FONT_FILE, SUBTITLE_BOLD_FONT_FILE)),
    reason="DejaVu fonts not installed (fonts-dejavu-core)",
)
WIDTH, HEIGHT = 320, 180
TARGET = RenderTarget(aspect_ratio=AspectRatioEnum.LANDSCAPE, width=WIDTH, height=HEIGHT, path="unused.mp4")
CUES = [
    SubtitleCue(start=0.2, end=0.6, lines=["Bom dia."]),
    SubtitleCue(start=0.6, end=1.0, lines=["Em 2024."]),
]
# Limited-range white and neutral chroma.
LUMA_WHITE = 235
NEUTRAL = 128


def coloured_frame():
    """A flat frame with strong chroma, so a neutral grey over it shows."""
    data = np.empty((HEIGHT * 3 // 2, WIDTH), dtype=np.uint8)
    data[:HEIGHT], data[HEIGHT:] = 90, 200
    return VideoFrame.from_ndarray(data, format=RENDER_PIXEL_FORMAT)


def planes(frame):
    data = frame.to_ndarray()
    chroma = data[HEIGHT:].reshape(2, HEIGHT // 2, WIDTH // 2)
    return data[:HEIGHT], chroma[0], chroma[1]


def test_a_frame_outside_every_cue_is_returned_as_it_is():
    burner = SubtitleBurner(CUES, CaptionStyle.CLASSIC)
    frame = coloured_frame()

    assert burner(frame, 0.1, TARGET) is frame
    assert burner(frame, 1.0, TARGET) is frame  # a cue's end is not in it


def test_the_frame_it_gets_is_never_changed():
    burner = SubtitleBurner(CUES, CaptionStyle.CLASSIC)
    frame = coloured_frame()
    before = frame.to_ndarray()

    burned = burner(frame, 0.3, TARGET)

    assert burned is not frame
    assert (frame.to_ndarray() == before).all()
    assert (burned.to_ndarray() != before).any()


def test_a_boxed_cue_turns_its_box_white_and_neutral():
    image = draw_cue(["Bom dia."], WIDTH, HEIGHT, CaptionStyle.BOXED)

    luma, blue, red = planes(SubtitleBurner(CUES, CaptionStyle.BOXED)(coloured_frame(), 0.3, TARGET))

    assert luma[image.y, image.x] == LUMA_WHITE
    assert blue[image.y // 2, image.x // 2] == red[image.y // 2, image.x // 2] == NEUTRAL
    assert luma[0, 0] == 90 and blue[0, 0] == red[0, 0] == 200  # the picture around the cue is untouched


def test_each_cue_shows_its_own_text():
    burner = SubtitleBurner(CUES, CaptionStyle.CLASSIC)

    first = burner(coloured_frame(), 0.3, TARGET).to_ndarray()
    again = burner(coloured_frame(), 0.5, TARGET).to_ndarray()
    second = burner(coloured_frame(), 0.7, TARGET).to_ndarray()

    assert (first == again).all()
    assert (first != second).any()


def test_a_minimal_cue_lets_the_picture_show_through():
    luma, _, _ = planes(SubtitleBurner(CUES, CaptionStyle.MINIMAL)(coloured_frame(), 0.3, TARGET))

    assert 90 < luma.max() < LUMA_WHITE


def test_the_rendered_clip_shows_each_cue_only_during_its_time(tmp_path):
    source = write_timed_video(tmp_path / "source.mp4", 3)
    parts = [RenderPart(start=0.5, end=1.5)]
    plain = RenderTarget(aspect_ratio=AspectRatioEnum.LANDSCAPE, width=WIDTH, height=HEIGHT, path=tmp_path / "a.mp4")
    burned = RenderTarget(aspect_ratio=AspectRatioEnum.LANDSCAPE, width=WIDTH, height=HEIGHT, path=tmp_path / "b.mp4")
    cue = SubtitleCue(start=0.2, end=0.6, lines=["Bom dia."])
    image = draw_cue(cue.lines, WIDTH, HEIGHT, CaptionStyle.CLASSIC)
    rows, columns, _ = image.pixels.shape

    render_clip(source, parts, [plain])
    render_clip(source, parts, [burned], decorate=SubtitleBurner([cue], CaptionStyle.CLASSIC))

    with av.open(str(plain.path)) as a, av.open(str(burned.path)) as b:
        frames = list(zip(a.decode(video=0), b.decode(video=0)))
    assert len(frames) == FRAME_RATE
    for number, (without, with_cue) in enumerate(frames):
        area = (slice(image.y, image.y + rows), slice(image.x, image.x + columns))
        difference = np.abs(
            without.to_ndarray(format="gray")[area].astype(int) - with_cue.to_ndarray(format="gray")[area].astype(int)
        ).mean()
        if cue.start <= number / FRAME_RATE < cue.end:
            assert difference > 20, number
        else:
            assert difference < 5, number