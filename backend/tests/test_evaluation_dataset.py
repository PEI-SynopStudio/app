import json
import os
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import RecordingKindEnum
from app.schemas.evaluation import EvaluationAnnotation, EvaluationDataset, ReferenceClip

EXAMPLE_ANNOTATION = Path(__file__).parent / "data" / "evaluation" / "example_annotation.json"
# The annotations folder of the real dataset (docs/evaluation-dataset.md, section 5); never set in CI.
EVALUATION_DATASET_DIR = os.environ.get("EVALUATION_DATASET_DIR")


def _example() -> dict:
    return json.loads(EXAMPLE_ANNOTATION.read_text(encoding="utf-8"))


def _annotation_of_kind(kind: str, number: int = 1) -> dict:
    annotation = _example()
    annotation["recording"].update(id=f"{kind}-{number:02d}", kind=kind)
    return annotation


def test_example_annotation_is_valid():
    annotation = EvaluationAnnotation.model_validate_json(EXAMPLE_ANNOTATION.read_bytes())

    assert annotation.recording.kind == RecordingKindEnum.LECTURE
    assert annotation.transcript_window.seconds == pytest.approx(300.0)
    assert len(annotation.clips) == 5
    assert {turn.speaker for turn in annotation.turns} == {speaker.label for speaker in annotation.speakers}


@pytest.mark.parametrize(("start", "end"), [(3.2, 8.2), (76.1, 256.1)])
def test_clip_of_exactly_the_minimum_or_maximum_duration_is_accepted(start, end):
    ReferenceClip(start=start, end=end, reason="reason", annotator="TL")


def test_turns_of_different_speakers_may_overlap():
    annotation = EvaluationAnnotation.model_validate_json(EXAMPLE_ANNOTATION.read_bytes())

    overlaps = [
        (previous, turn)
        for previous, turn in zip(annotation.turns, annotation.turns[1:])
        if turn.start < previous.end and turn.speaker != previous.speaker
    ]
    assert overlaps


INVALID_ANNOTATIONS = [
    pytest.param(lambda a: a.update(format_version=2), "less than or equal to 1", id="unknown-format-version"),
    pytest.param(lambda a: a.update(notes="extra"), "Extra inputs are not permitted", id="unknown-field"),
    pytest.param(lambda a: a["recording"].update(kind="podcast"), "Input should be", id="unknown-kind"),
    pytest.param(lambda a: a["recording"].update(id="debate-01"), "must start with its kind", id="id-of-another-kind"),
    pytest.param(
        lambda a: a["recording"].update(duration_seconds=1199.0), "greater than or equal to 1200", id="recording-too-short"
    ),
    pytest.param(
        lambda a: a["recording"].update(duration_seconds=3601.0), "less than or equal to 3600", id="recording-too-long"
    ),
    pytest.param(lambda a: a["recording"].pop("licence"), "Field required", id="no-licence"),
    pytest.param(lambda a: a["recording"].update(permission_document=""), "should match pattern", id="no-permission"),
    pytest.param(
        lambda a: a["recording"].update(permission_document="../secret.pdf"),
        "should match pattern",
        id="permission-outside-its-folder",
    ),
    pytest.param(lambda a: a["transcript_window"].update(end=890.0), "it must last 300 s", id="window-not-5-minutes"),
    pytest.param(
        lambda a: a["transcript_window"].update(start=2500.0, end=2800.0),
        "after the end of the recording",
        id="window-after-the-recording",
    ),
    pytest.param(lambda a: a["speakers"][0].update(label="Speaker 1"), "should match pattern", id="bad-speaker-label"),
    pytest.param(lambda a: a["speakers"].append({"label": "S1"}), "declared more than once", id="speaker-declared-twice"),
    pytest.param(lambda a: a["speakers"].append({"label": "S9"}), "has no turn", id="speaker-without-turns"),
    pytest.param(lambda a: a["turns"][0].update(speaker="S9"), "not declared in speakers", id="unknown-speaker"),
    pytest.param(lambda a: a["turns"][0].update(start=590.0), "outside the transcript window", id="turn-before-window"),
    pytest.param(lambda a: a["turns"][-1].update(end=905.0), "outside the transcript window", id="turn-after-window"),
    pytest.param(lambda a: a["turns"].reverse(), "sorted by start", id="turns-not-sorted"),
    pytest.param(lambda a: a["turns"][0].update(end=600.0), "must be after start", id="turn-ends-at-its-start"),
    pytest.param(lambda a: a["turns"][0].update(text="   "), "at least 1 character", id="turn-without-text"),
    pytest.param(lambda a: a["clips"].pop(), "at least 5 items", id="four-clips"),
    pytest.param(lambda a: a["clips"].append(dict(a["clips"][0])), "at most 5 items", id="six-clips"),
    pytest.param(lambda a: a["clips"][0].update(end=639.0), "it must last 5 to 180 s", id="clip-too-short"),
    pytest.param(lambda a: a["clips"][0].update(end=816.0), "it must last 5 to 180 s", id="clip-too-long"),
    pytest.param(
        lambda a: a["clips"][4].update(start=2700.0, end=2720.0),
        "after the end of the recording",
        id="clip-after-the-recording",
    ),
    pytest.param(lambda a: a["clips"][1].update(start=680.0, end=720.0), "overlaps the one", id="clips-overlap"),
    pytest.param(lambda a: a["clips"][0].update(reason=""), "at least 1 character", id="clip-without-reason"),
    pytest.param(lambda a: a["clips"][0].pop("annotator"), "Field required", id="clip-without-annotator"),
]


@pytest.mark.parametrize(("change", "message"), INVALID_ANNOTATIONS)
def test_invalid_annotation_is_refused(change, message):
    annotation = _example()
    change(annotation)

    with pytest.raises(ValidationError, match=re.escape(message)):
        EvaluationAnnotation.model_validate(annotation)


def test_dataset_with_one_recording_of_each_kind_is_valid():
    dataset = EvaluationDataset.model_validate(
        {"annotations": [_annotation_of_kind(kind.value) for kind in RecordingKindEnum]}
    )

    assert {annotation.recording.kind for annotation in dataset.annotations} == set(RecordingKindEnum)


@pytest.mark.parametrize(
    ("annotations", "message"),
    [
        pytest.param(
            [_annotation_of_kind("lecture"), _annotation_of_kind("debate")],
            "one recording of each kind",
            id="missing-kind",
        ),
        pytest.param(
            [_annotation_of_kind("lecture"), _annotation_of_kind("lecture", 2), _annotation_of_kind("debate")],
            "one recording of each kind",
            id="repeated-kind",
        ),
        pytest.param(
            [_annotation_of_kind(kind.value) for kind in RecordingKindEnum] + [_annotation_of_kind("lecture")],
            "appears more than once",
            id="repeated-id",
        ),
    ],
)
def test_invalid_dataset_is_refused(annotations, message):
    with pytest.raises(ValidationError, match=re.escape(message)):
        EvaluationDataset.model_validate({"annotations": annotations})


@pytest.mark.skipif(not EVALUATION_DATASET_DIR, reason="set EVALUATION_DATASET_DIR to check the real dataset")
def test_real_dataset_is_valid():
    annotations_dir = Path(EVALUATION_DATASET_DIR)
    shared_folder = annotations_dir.parent
    assert annotations_dir.is_dir(), f"EVALUATION_DATASET_DIR is not a folder: {annotations_dir}"
    paths = sorted(annotations_dir.glob("*.json"))
    assert paths, f"No annotation (*.json) in {annotations_dir}: point EVALUATION_DATASET_DIR to the annotations folder"

    annotations = []
    for path in paths:
        try:
            annotations.append(EvaluationAnnotation.model_validate_json(path.read_bytes()))
        except ValidationError as error:
            pytest.fail(f"{path.name}: {error}")
    EvaluationDataset(annotations=annotations)

    for path, annotation in zip(paths, annotations):
        assert path.stem == annotation.recording.id, f"{path.name}: the file name must be the recording id"
        permission = shared_folder / annotation.recording.permission_document
        assert permission.is_file(), f"{path.name}: permission document {permission} not found"
