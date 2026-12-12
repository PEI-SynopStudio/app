import json

import pytest
from sqlalchemy import select

from app.database.models import ClipRender, TranscriptWord
from app.services.clips.clips import review_clip
from app.services.clips.exports import ClipNotRenderedError, read_clip_export
from app.services.clips.renders import ClipNotApprovedError
from app.services.workflow.render_results import export_file_key
from test_clip_renders import REJECT, approved, complete, render_keys, transcript  # noqa: F401
from test_clip_renders import request as request_render
from test_submission import dispatcher, storage  # noqa: F401
from test_transcription_results import transcription  # noqa: F401


@pytest.fixture
def rendered(db, approved, dispatcher):
    """The approved clip of the whole transcript with both MP4 files of a finished render (part 0.9–2.75 s)."""
    clip, object_storage = approved
    complete(db, request_render(db, clip, object_storage, dispatcher), object_storage)
    return clip, object_storage


def export(db, clip, object_storage):
    return read_clip_export(db, object_storage, str(clip.project_id), str(clip.id))


def stored_metadata(db, clip, object_storage):
    key = export_file_key(db.get(ClipRender, clip.id).files, "metadata.json")
    return json.loads(object_storage.objects[(str(clip.project_id), key)])


def test_an_approved_clip_is_exported_with_signed_links_to_its_files(db, rendered):
    clip, object_storage = rendered

    package = export(db, clip, object_storage)

    assert [(file.kind.value, file.name) for file in package.files] == [
        ("video", "clip-1-landscape.mp4"),
        ("video", "clip-1-portrait.mp4"),
        ("metadata", "clip-1-metadata.json"),
    ]
    assert [file.aspect_ratio and file.aspect_ratio.value for file in package.files] == ["16:9", "9:16", None]
    assert package.files[2].download_url.endswith(
        "/metadata.json?type=application/json&expires=3600&download=clip-1-metadata.json"
    )
    assert (package.number, package.title, package.expires_in_seconds) == (1, clip.title, 3600)


def test_the_metadata_holds_the_source_intervals_and_the_ai_marking(db, rendered):
    clip, object_storage = rendered

    export(db, clip, object_storage)

    metadata = stored_metadata(db, clip, object_storage)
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
    assert (metadata["version"], metadata["number"]) == (1, 1)
    assert metadata["approved_at"] is not None


def test_a_word_corrected_after_the_render_is_exported_as_corrected(db, rendered):
    clip, object_storage = rendered
    db.scalar(select(TranscriptWord).where(TranscriptWord.position == 3)).text = "2025."
    db.commit()

    export(db, clip, object_storage)

    assert stored_metadata(db, clip, object_storage)["intervals"][0]["text"] == "Bom dia. Em 2025."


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
    assert len(render_keys(object_storage)) == 3

    review_clip(db, object_storage, str(clip.project_id), str(clip.id), REJECT, actor=user)

    assert render_keys(object_storage) == []


def test_a_new_render_removes_the_export_files_of_the_previous_one(db, rendered, dispatcher):
    clip, object_storage = rendered
    export(db, clip, object_storage)

    new_keys = complete(db, request_render(db, clip, object_storage, dispatcher), object_storage)

    assert render_keys(object_storage) == sorted(new_keys)