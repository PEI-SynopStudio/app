import json
import re

import pytest
from sqlalchemy import select

from app.core.config import WEBVTT_CUE_MAX_CHARACTERS, WEBVTT_CUE_MAX_LINES, WEBVTT_LINE_MAX_CHARACTERS
from app.database.models import ClipRender, TranscriptWord
from app.services.clips.clips import review_clip
from app.services.clips.exports import ClipNotRenderedError, read_clip_export
from app.services.clips.renders import ClipNotApprovedError
from app.services.clips.sentences import join_words
from app.services.workflow.render_results import export_file_key
from test_clip_renders import REJECT, approved, complete, render_keys, transcript  # noqa: F401
from test_clip_renders import request as request_render
from test_submission import dispatcher, storage  # noqa: F401
from test_transcription_results import transcription  # noqa: F401

# A WebVTT cue timing line: HH:MM:SS.mmm --> HH:MM:SS.mmm.
TIMING = re.compile(r"^(\d{2}):([0-5]\d):([0-5]\d)\.(\d{3}) --> (\d{2}):([0-5]\d):([0-5]\d)\.(\d{3})$")


@pytest.fixture
def rendered(db, approved, dispatcher):
    """The approved clip of the whole transcript with both MP4 files of a finished render (part 0.9–2.75 s)."""
    clip, object_storage = approved
    complete(db, request_render(db, clip, object_storage, dispatcher), object_storage)
    return clip, object_storage


def export(db, clip, object_storage):
    return read_clip_export(db, object_storage, str(clip.project_id), str(clip.id))


def stored(db, clip, object_storage):
    """The exported subtitles as text and the exported metadata as JSON."""
    files, project_id = db.get(ClipRender, clip.id).files, str(clip.project_id)
    subtitles = object_storage.objects[(project_id, export_file_key(files, "subtitles.vtt"))].decode()
    metadata = json.loads(object_storage.objects[(project_id, export_file_key(files, "metadata.json"))])
    return subtitles, metadata


def parse_webvtt(text):
    """The cues of a WebVTT file as (start, end, lines); fails on anything that is not valid WebVTT."""
    assert text.startswith("WEBVTT\n\n") and text.endswith("\n") and not text.endswith("\n\n")
    _, *blocks = text[:-1].split("\n\n")
    cues = []
    for block in blocks:
        timing, *lines = block.split("\n")
        match = TIMING.match(timing)
        assert match is not None and lines and all(lines)
        values = [int(value) for value in match.groups()]
        start = values[0] * 3600 + values[1] * 60 + values[2] + values[3] / 1000
        end = values[4] * 3600 + values[5] * 60 + values[6] + values[7] / 1000
        cues.append((start, end, lines))
    return cues


def test_an_approved_clip_is_exported_with_signed_links_to_its_four_files(db, rendered):
    clip, object_storage = rendered

    package = export(db, clip, object_storage)

    assert [(file.kind.value, file.name) for file in package.files] == [
        ("video", "clip-1-landscape.mp4"),
        ("video", "clip-1-portrait.mp4"),
        ("subtitles", "clip-1-subtitles.vtt"),
        ("metadata", "clip-1-metadata.json"),
    ]
    assert [file.aspect_ratio and file.aspect_ratio.value for file in package.files] == ["16:9", "9:16", None, None]
    assert package.files[2].download_url.endswith(
        "/subtitles.vtt?type=text/vtt; charset=utf-8&expires=3600&download=clip-1-subtitles.vtt"
    )
    subtitles, _ = stored(db, clip, object_storage)
    assert package.files[2].size_bytes == len(subtitles.encode())
    assert (package.number, package.title, package.expires_in_seconds) == (1, clip.title, 3600)


def test_the_subtitles_are_the_transcript_timed_from_the_start_of_the_clip(db, rendered):
    clip, object_storage = rendered

    export(db, clip, object_storage)

    subtitles, _ = stored(db, clip, object_storage)
    assert subtitles == (
        "WEBVTT\n\n"
        "00:00:00.100 --> 00:00:00.750\nBom dia.\n\n"
        "00:00:01.100 --> 00:00:01.750\nEm 2024.\n"
    )


def test_the_exported_webvtt_is_valid_and_its_text_is_the_clips_words(db, rendered):
    clip, object_storage = rendered

    export(db, clip, object_storage)

    subtitles, _ = stored(db, clip, object_storage)
    cues = parse_webvtt(subtitles)
    duration = db.get(ClipRender, clip.id).files[0]["duration_seconds"]
    assert all(0 <= start < end <= duration for start, end, _ in cues)
    assert all(before[1] <= after[0] for before, after in zip(cues, cues[1:]))
    assert all(len(lines) <= WEBVTT_CUE_MAX_LINES for _, _, lines in cues)
    assert all(len(line) <= WEBVTT_LINE_MAX_CHARACTERS for _, _, lines in cues for line in lines)
    assert all(len(" ".join(lines)) <= WEBVTT_CUE_MAX_CHARACTERS for _, _, lines in cues)
    words = db.scalars(select(TranscriptWord.text).order_by(TranscriptWord.position)).all()
    assert " ".join(line for _, _, lines in cues for line in lines) == join_words(words)


def test_the_metadata_holds_the_source_intervals_and_the_ai_marking(db, rendered):
    clip, object_storage = rendered

    export(db, clip, object_storage)

    _, metadata = stored(db, clip, object_storage)
    assert metadata["intervals"] == [{
        "first_sentence": 0, "last_sentence": 1, "first_word": 0, "last_word": 3, "start": 1.0, "end": 2.65,
        "text": "Bom dia. Em 2024.", "video_start": 0.1, "video_end": 1.75,
    }]
    assert metadata["ai"] == {
        "ai_generated": True,
        "generated_fields": ["title", "rationale"],
        "provider": clip.llm_provider,
        "model": clip.llm_model,
        "prompt_versions": clip.prompt_versions,
    }
    assert metadata["source"] == {
        "project_id": str(clip.project_id), "title": "Debate", "author": "University of Aveiro", "speakers": ["Ana"],
        "recording_date": "2026-10-01", "license_type": "creative_commons", "copyright_notice": "CC BY 4.0",
        "language": "pt",
    }
    assert [video["file_name"] for video in metadata["videos"]] == ["clip-1-landscape.mp4", "clip-1-portrait.mp4"]
    assert (metadata["version"], metadata["number"], metadata["subtitles_file"]) == (1, 1, "clip-1-subtitles.vtt")
    assert metadata["approved_at"] is not None


def test_a_word_corrected_after_the_render_is_exported_as_corrected(db, rendered):
    clip, object_storage = rendered
    db.scalar(select(TranscriptWord).where(TranscriptWord.position == 3)).text = "2025."
    db.commit()

    export(db, clip, object_storage)

    subtitles, metadata = stored(db, clip, object_storage)
    assert "\nEm 2025.\n" in subtitles
    assert metadata["intervals"][0]["text"] == "Bom dia. Em 2025."


def test_only_approved_clips_are_exported(db, rendered, user):
    clip, object_storage = rendered
    review_clip(db, object_storage, str(clip.project_id), str(clip.id), REJECT, actor=user)

    with pytest.raises(ClipNotApprovedError):
        export(db, clip, object_storage)


def test_a_clip_is_exported_once_its_render_finished(db, approved, dispatcher):
    clip, object_storage = approved
    with pytest.raises(ClipNotRenderedError):
        export(db, clip, object_storage)

    request_render(db, clip, object_storage, dispatcher)

    with pytest.raises(ClipNotRenderedError):
        export(db, clip, object_storage)


def test_the_export_files_go_with_the_render_when_the_clip_is_rejected(db, rendered, user):
    clip, object_storage = rendered
    export(db, clip, object_storage)
    assert len(render_keys(object_storage)) == 4

    review_clip(db, object_storage, str(clip.project_id), str(clip.id), REJECT, actor=user)

    assert render_keys(object_storage) == []


def test_a_new_render_removes_the_export_files_of_the_previous_one(db, rendered, dispatcher):
    clip, object_storage = rendered
    export(db, clip, object_storage)

    new_keys = complete(db, request_render(db, clip, object_storage, dispatcher), object_storage)

    assert render_keys(object_storage) == sorted(new_keys)