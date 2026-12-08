import os
import time
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.services.speech.models import load_diarizer
from app.services.speech.speakers import normalize_labels

TEST_DIARIZATION_MODEL = os.environ.get("TEST_DIARIZATION_MODEL")
TEST_DIARIZATION_WAV = os.environ.get("TEST_DIARIZATION_WAV")

pytestmark = [
    pytest.mark.diarization,
    pytest.mark.skipif(
        not (TEST_DIARIZATION_MODEL and TEST_DIARIZATION_WAV),
        reason="set TEST_DIARIZATION_MODEL and TEST_DIARIZATION_WAV to run the real diarization model",
    ),
]


@pytest.fixture
def diarizer(monkeypatch):
    monkeypatch.setenv("DIARIZATION_MODEL", TEST_DIARIZATION_MODEL)
    get_settings.cache_clear()
    load_diarizer.cache_clear()
    yield load_diarizer()
    get_settings.cache_clear()
    load_diarizer.cache_clear()


def test_real_model_finds_the_speakers_of_a_recording(diarizer):
    started = time.monotonic()
    turns = normalize_labels(diarizer.diarize(Path(TEST_DIARIZATION_WAV), None, lambda percent: None))
    seconds = time.monotonic() - started

    audio_seconds = max((turn.end for turn in turns), default=0.0)
    print(f"\n{diarizer.name} (revision {diarizer.revision}): {len(turns)} turns, "
          f"{len({turn.speaker for turn in turns})} speakers, {seconds:.1f} s for {audio_seconds:.0f} s of audio")
    for turn in turns[:30]:
        print(f"{turn.start:8.2f} {turn.end:8.2f} {turn.speaker}")
    assert diarizer.revision
    assert all(turn.end > turn.start for turn in turns)
