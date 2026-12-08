from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.config import JOB_STEP_WEIGHTS, JobTypeEnum
from app.schemas.clips import SourceInterval
from app.schemas.job import ClipRenderParams, JobRequestMessage
from app.schemas.render import RenderPart


def interval(start, end):
    return SourceInterval(first_sentence=0, last_sentence=1, first_word=0, last_word=9, start=start, end=end)


def test_request_message_carries_the_render():
    params = ClipRenderParams(clip_id=uuid4(), intervals=[interval(10.0, 20.0)], parts=[RenderPart(start=9.9, end=20.1)])
    msg = JobRequestMessage(
        job_id=uuid4(), project_id=uuid4(), parameters=params, source_key="source/original.mp4", time_offset_seconds=50.0
    )

    restored = JobRequestMessage.model_validate_json(msg.model_dump_json())
    assert isinstance(restored.parameters, ClipRenderParams)
    assert restored.parameters.job_type == JobTypeEnum.CLIP_RENDER.value
    assert restored.parameters.parts == [RenderPart(start=9.9, end=20.1)]
    assert (restored.source_key, restored.time_offset_seconds) == ("source/original.mp4", 50.0)


def test_part_must_end_after_it_starts():
    with pytest.raises(ValidationError):
        RenderPart(start=5.0, end=5.0)


def test_each_part_must_contain_its_interval():
    with pytest.raises(ValidationError):
        ClipRenderParams(clip_id=uuid4(), intervals=[interval(10.0, 20.0)], parts=[RenderPart(start=10.5, end=20.1)])


def test_one_part_per_interval():
    with pytest.raises(ValidationError):
        ClipRenderParams(
            clip_id=uuid4(),
            intervals=[interval(10.0, 20.0), interval(30.0, 40.0)],
            parts=[RenderPart(start=10.0, end=20.0)],
        )


def test_render_steps_cover_the_whole_progress_in_order():
    weights = list(JOB_STEP_WEIGHTS[JobTypeEnum.CLIP_RENDER].values())

    assert (weights[0][0], weights[-1]) == (0.0, (100.0, 100.0))
    assert all(previous[1] == current[0] for previous, current in zip(weights, weights[1:]))
