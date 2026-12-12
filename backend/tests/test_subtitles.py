import pytest

from app.schemas.render import RenderedPart
from app.schemas.subtitles import SubtitleCue, SubtitleWord
from app.services.clips import subtitles
from app.services.clips.subtitles import build_cues, write_webvtt

# The render of the clip tests: the whole synthetic transcript, padded by 0.1 s.
PART = RenderedPart(start=0.9, end=2.75, output_start=0.0)
LONG_PART = RenderedPart(start=0.0, end=60.0, output_start=0.0)


def word(text, start, end=None, speaker=None):
    return SubtitleWord(text=text, start=start, end=start + 0.3 if end is None else end, speaker=speaker)


def lines(cues):
    return [cue.lines for cue in cues]


def test_each_sentence_is_a_cue_timed_from_the_start_of_the_clip():
    words = [word("Bom", 1.0), word("dia.", 1.35), word("Em", 2.0), word("2024.", 2.35)]

    assert build_cues([PART], [words]) == [
        SubtitleCue(start=0.1, end=0.75, lines=["Bom dia."]),
        SubtitleCue(start=1.1, end=1.75, lines=["Em 2024."]),
    ]


def test_a_cue_never_spans_a_cut_between_parts():
    parts = [RenderedPart(start=0.9, end=1.4, output_start=0.0), RenderedPart(start=1.9, end=2.75, output_start=0.5)]

    cues = build_cues(parts, [[word("Bom", 1.0)], [word("Em", 2.0), word("2024", 2.35)]])

    assert cues == [
        SubtitleCue(start=0.1, end=0.4, lines=["Bom"]),
        SubtitleCue(start=0.6, end=1.25, lines=["Em 2024"]),
    ]


def test_lines_and_cues_keep_to_the_configured_lengths(monkeypatch):
    monkeypatch.setattr(subtitles, "WEBVTT_LINE_MAX_CHARACTERS", 15)
    monkeypatch.setattr(subtitles, "WEBVTT_CUE_MAX_CHARACTERS", 23)
    words = [word("palavra", 1.0 + 0.4 * index) for index in range(5)]

    assert lines(build_cues([LONG_PART], [words])) == [["palavra palavra", "palavra"], ["palavra palavra"]]


def test_a_cue_has_at_most_the_configured_lines(monkeypatch):
    monkeypatch.setattr(subtitles, "WEBVTT_LINE_MAX_CHARACTERS", 15)
    monkeypatch.setattr(subtitles, "WEBVTT_CUE_MAX_CHARACTERS", 100)
    words = [word("palavra", 1.0 + 0.4 * index) for index in range(6)]

    assert lines(build_cues([LONG_PART], [words])) == [["palavra palavra"] * 2, ["palavra palavra"]]


def test_a_word_longer_than_a_line_is_never_cut(monkeypatch):
    monkeypatch.setattr(subtitles, "WEBVTT_LINE_MAX_CHARACTERS", 5)

    assert lines(build_cues([LONG_PART], [[word("inconstitucionalmente", 1.0)]])) == [["inconstitucionalmente"]]


def test_a_hyphenated_part_stays_with_its_word():
    words = [word("Isto", 1.0), word("motiva", 1.35), word("-nos.", 1.7)]

    assert lines(build_cues([LONG_PART], [words])) == [["Isto motiva-nos."]]


def test_a_new_speaker_or_a_long_pause_starts_a_new_cue():
    words = [
        word("Sim", 1.0, speaker="SPEAKER_01"),
        word("Não", 1.4, speaker="SPEAKER_02"),
        word("Talvez", 2.8, speaker="SPEAKER_02"),
    ]

    assert lines(build_cues([LONG_PART], [words])) == [["Sim"], ["Não"], ["Talvez"]]


def test_a_cue_has_a_maximum_duration():
    words = [word("sim", 0.9 * index) for index in range(8)]

    assert lines(build_cues([LONG_PART], [words])) == [[" ".join(["sim"] * 7)], ["sim"]]


def test_a_word_without_duration_still_shows():
    [cue] = build_cues([LONG_PART], [[word("Sim.", 1.0, end=1.0)]])

    assert (cue.start, cue.end) == (1.0, 1.04)


def test_every_part_needs_its_words():
    with pytest.raises(ValueError):
        build_cues([PART], [])


def test_the_file_is_webvtt_with_escaped_text():
    cues = [
        SubtitleCue(start=0.1, end=0.75, lines=["Bom dia."]),
        SubtitleCue(start=3661.5, end=3662.0, lines=["<b> & -->", "fim"]),
    ]

    assert write_webvtt(cues) == (
        "WEBVTT\n\n"
        "00:00:00.100 --> 00:00:00.750\nBom dia.\n\n"
        "01:01:01.500 --> 01:01:02.000\n&lt;b&gt; &amp; --&gt;\nfim\n"
    )