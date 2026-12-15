import threading
import uuid

import av
import numpy as np
import pytest

from app.core.config import (
    ERROR_CLIP_RENDER_INTERNAL,
    ERROR_STORAGE_UNAVAILABLE,
    SUBTITLE_FONT_DIR,
    SUBTITLE_FONT_FILE,
    AspectRatioEnum,
    CaptionStyle,
    JobErrorCodeEnum,
    JobStatusEnum,
    JobStepProcessingEnum,
)
from app.schemas.clips import SourceInterval
from app.schemas.job import ClipRenderParams, JobRequestMessage
from app.schemas.render import ClipRenderOutput, RenderPart, RenderSubtitles
from app.schemas.subtitles import SubtitleCue
from app.services.storage.local import LocalStorage
from app.services.video.captions import draw_cue
from app.services.workflow import render_pipeline
from app.services.workflow.render_pipeline import run_clip_render
from in_memory_object_storage import InMemoryObjectStorage, UnavailableObjectStorage
from timed_media import FRAME_RATE, frame_numbers, shown_number, source_time, write_timed_video

SOURCE_KEY = "source/original.mp4"
# The source was imported from 50 s of the original recording, so its time 0 is 50 s of the transcript.
OFFSET = 50.0
PARTS = [(51.37, 53.11), (56.02, 57.5)]


@pytest.fixture(autouse=True)
def small_sizes(monkeypatch):
    monkeypatch.setattr(
        render_pipeline, "RENDER_SIZES", {AspectRatioEnum.LANDSCAPE: (320, 180), AspectRatioEnum.PORTRAIT: (180, 320)}
    )


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(tmp_path / "media")


@pytest.fixture
def project_id():
    return str(uuid.uuid4())


@pytest.fixture
def object_storage(project_id, tmp_path):
    storage = InMemoryObjectStorage()
    storage.objects[(project_id, SOURCE_KEY)] = write_timed_video(tmp_path / "original.mp4", 10).read_bytes()
    return storage


def request(project_id, parts=PARTS, source_key=SOURCE_KEY, subtitles=None):
    intervals = [
        SourceInterval(first_sentence=0, last_sentence=0, first_word=0, last_word=0, start=start, end=end)
        for start, end in parts
    ]
    return JobRequestMessage(
        job_id=uuid.uuid4(),
        project_id=project_id,
        parameters=ClipRenderParams(
            clip_id=uuid.uuid4(),
            intervals=intervals,
            parts=[RenderPart(start=start, end=end) for start, end in parts],
            subtitles=subtitles,
        ),
        source_key=source_key,
        time_offset_seconds=OFFSET,
    )


def run(storage, object_storage, job, cancelled=None, emit=None):
    events = []

    def collect(event):
        events.append(event)
        if emit is not None:
            emit(event)

    return run_clip_render(storage, object_storage, job, collect, cancelled), events


def render_keys(object_storage):
    return sorted(key for _, key in object_storage.objects if key.startswith("renders/"))


def scratch_dir(storage, project_id, job):
    return storage.project_dir(project_id) / "renders" / str(job.job_id)


def test_both_formats_are_stored_and_reported(storage, object_storage, project_id):
    job = request(project_id)

    final, events = run(storage, object_storage, job)

    assert final.status == JobStatusEnum.COMPLETED
    output = ClipRenderOutput.model_validate(final.output)
    folder = f"renders/{job.parameters.clip_id}/{job.job_id}"
    assert [(file.aspect_ratio, file.key, file.width, file.height) for file in output.files] == [
        (AspectRatioEnum.LANDSCAPE, f"{folder}/landscape.mp4", 320, 180),
        (AspectRatioEnum.PORTRAIT, f"{folder}/portrait.mp4", 180, 320),
    ]
    assert all(file.size_bytes == len(object_storage.objects[(project_id, file.key)]) for file in output.files)
    assert all(file.duration_seconds == 3.22 and file.frame_rate == FRAME_RATE for file in output.files)
    assert [(part.start, part.end, part.output_start) for part in output.parts] == [
        (51.37, 53.11, 0.0), (56.02, 57.5, 1.74),
    ]
    steps = [event.step for event in events if event.status == JobStatusEnum.PROCESSING and event.step_progress == 0]
    assert steps == [
        JobStepProcessingEnum.INITIALIZING,
        JobStepProcessingEnum.DOWNLOADING_MEDIA,
        JobStepProcessingEnum.RENDERING_CLIP,
        JobStepProcessingEnum.PERSISTING_RESULTS,
        JobStepProcessingEnum.CLEANING_UP,
    ]


def test_original_seconds_are_cut_from_the_source_that_starts_at_the_offset(storage, object_storage, project_id, tmp_path):
    final, _ = run(storage, object_storage, request(project_id))

    output = ClipRenderOutput.model_validate(final.output)
    rendered = tmp_path / "rendered.mp4"
    rendered.write_bytes(object_storage.objects[(project_id, output.files[0].key)])
    in_source = [(start - OFFSET, end - OFFSET) for start, end in PARTS]
    starts = [part.output_start for part in output.parts]
    for time, number in frame_numbers(rendered):
        assert number == shown_number(source_time(in_source, starts, time))

@pytest.mark.skipif(
    not (SUBTITLE_FONT_DIR / SUBTITLE_FONT_FILE).exists(), reason="DejaVu fonts not installed (fonts-dejavu-core)"
)
def test_the_subtitles_are_burned_into_both_files(storage, object_storage, project_id, tmp_path):
    cue = SubtitleCue(start=0.2, end=0.6, lines=["Bom dia."])
    subtitles = RenderSubtitles(style=CaptionStyle.CLASSIC, cues=[cue])

    plain, _ = run(storage, object_storage, request(project_id))
    burned, _ = run(storage, object_storage, request(project_id, subtitles=subtitles))

    plain_files = ClipRenderOutput.model_validate(plain.output).files
    burned_files = ClipRenderOutput.model_validate(burned.output).files
    assert [file.subtitles_style for file in plain_files] == [None, None]
    assert [file.subtitles_style for file in burned_files] == [CaptionStyle.CLASSIC, CaptionStyle.CLASSIC]
    for without, with_cue in zip(plain_files, burned_files):
        image = draw_cue(cue.lines, with_cue.width, with_cue.height, CaptionStyle.CLASSIC)
        rows, columns, _ = image.pixels.shape
        area = (slice(image.y, image.y + rows), slice(image.x, image.x + columns))
        frames = zip(
            grey_frames(object_storage, project_id, without.key, tmp_path / "plain.mp4"),
            grey_frames(object_storage, project_id, with_cue.key, tmp_path / "burned.mp4"),
        )
        for number, (a, b) in enumerate(frames):
            difference = np.abs(a[area].astype(int) - b[area].astype(int)).mean()
            if cue.start <= number / FRAME_RATE < cue.end:
                assert difference > 20, (with_cue.aspect_ratio, number)
            else:
                assert difference < 5, (with_cue.aspect_ratio, number)


def grey_frames(object_storage, project_id, key, path):
    path.write_bytes(object_storage.objects[(project_id, key)])
    with av.open(str(path)) as container:
        return [frame.to_ndarray(format="gray") for frame in container.decode(video=0)]


def test_the_scratch_files_are_removed(storage, object_storage, project_id):
    job = request(project_id)

    run(storage, object_storage, job)

    assert not scratch_dir(storage, project_id, job).exists()


def test_a_job_without_source_is_an_invalid_source(storage, object_storage, project_id):
    final, _ = run(storage, object_storage, request(project_id, source_key=None))

    assert (final.status, final.error_code) == (JobStatusEnum.FAILED, JobErrorCodeEnum.INVALID_SOURCE)


def test_a_part_after_the_end_of_the_source_is_an_invalid_source(storage, object_storage, project_id):
    final, _ = run(storage, object_storage, request(project_id, parts=[(70.0, 72.0)]))

    assert (final.status, final.error_code) == (JobStatusEnum.FAILED, JobErrorCodeEnum.INVALID_SOURCE)


def test_an_unreadable_source_is_corrupted_media(storage, object_storage, project_id):
    object_storage.objects[(project_id, SOURCE_KEY)] = b"not a video"

    final, _ = run(storage, object_storage, request(project_id))

    assert (final.status, final.error_code) == (JobStatusEnum.FAILED, JobErrorCodeEnum.CORRUPTED_MEDIA)


def test_storage_outage_fails_as_internal_error(storage, project_id):
    job = request(project_id)

    final, _ = run(storage, UnavailableObjectStorage(), job)

    assert (final.status, final.error_code, final.error_message) == (
        JobStatusEnum.FAILED, JobErrorCodeEnum.INTERNAL_ERROR, ERROR_STORAGE_UNAVAILABLE,
    )
    assert not scratch_dir(storage, project_id, job).exists()


def test_unexpected_error_is_reported_and_raised(storage, object_storage, project_id, monkeypatch):
    def broken(*arguments, **options):
        raise KeyError("bug")

    monkeypatch.setattr(render_pipeline, "render_clip", broken)
    events = []

    with pytest.raises(KeyError):
        run_clip_render(storage, object_storage, request(project_id), events.append)

    assert (events[-1].status, events[-1].error_code, events[-1].error_message) == (
        JobStatusEnum.FAILED, JobErrorCodeEnum.INTERNAL_ERROR, ERROR_CLIP_RENDER_INTERNAL,
    )


@pytest.mark.parametrize("step", [JobStepProcessingEnum.RENDERING_CLIP, JobStepProcessingEnum.PERSISTING_RESULTS])
def test_a_cancelled_job_stops_and_leaves_no_files(storage, object_storage, project_id, step):
    job, cancelled = request(project_id), threading.Event()

    def cancel_at_step(event):
        if event.step == step:
            cancelled.set()

    final, events = run(storage, object_storage, job, cancelled, cancel_at_step)

    assert final is None
    assert events[-1].status == JobStatusEnum.PROCESSING
    assert render_keys(object_storage) == []
    assert not scratch_dir(storage, project_id, job).exists()


def test_a_job_cancelled_in_the_queue_does_nothing(storage, object_storage, project_id):
    cancelled = threading.Event()
    cancelled.set()

    final, events = run(storage, object_storage, request(project_id), cancelled)

    assert (final, events) == (None, [])
