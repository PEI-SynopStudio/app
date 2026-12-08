import logging
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Optional, Tuple

from app.core.config import (
    ALIGNMENT_PAD_SECONDS,
    AUDIO_FILE,
    DIARIZATION_FILE,
    DIARIZATION_MAX_GAP_SECONDS,
    ERROR_AUDIO_KEY_MISSING,
    ERROR_STORAGE_UNAVAILABLE,
    ERROR_TRANSCRIPTION_INTERNAL,
    JSON_DUMP_MODE,
    LOG_DIARIZATION_FAILED,
    LOG_TRANSCRIPTION_FAILED,
    PARAMETER_ALIGNMENT_PAD_SECONDS,
    PARAMETER_CUT_PAUSE_SECONDS,
    PARAMETER_CUT_SEARCH_SECONDS,
    PARAMETER_DIARIZATION_MAX_GAP_SECONDS,
    PARAMETER_MAX_IDENTICAL_SEGMENTS,
    PARAMETER_MAX_SPEAKERS,
    PARAMETER_WINDOW_SECONDS,
    PROGRESS_MAX,
    PROGRESS_MIN,
    SPEECH_DIR,
    TRANSCRIPT_DIR,
    TRANSCRIPT_FILE,
    TRANSCRIPTION_CUT_PAUSE_SECONDS,
    TRANSCRIPTION_CUT_SEARCH_SECONDS,
    TRANSCRIPTION_WINDOW_SECONDS,
    TRANSCRIPT_TIME_DECIMALS,
    WHISPER_MAX_IDENTICAL_SEGMENTS,
    DiarizationStatusEnum,
    JobErrorCodeEnum,
    JobStatusEnum,
    JobStepProcessingEnum,
)
from app.core.exceptions import MediaRejectedError
from app.schemas.job import JobRequestMessage, JobUpdateEventSchema
from app.schemas.transcript import DiarizationDocument, SpeakerTurn, TranscriptDocument, TranscriptionOutput
from app.services.speech.alignment import align_segment
from app.services.speech.assembly import build_document, build_segment
from app.services.speech.audio import audio_duration_seconds, iter_audio_windows
from app.services.speech.diarization import Diarizer
from app.services.speech.models import LoadedAligner, LoadedWhisper
from app.services.speech.speakers import assign_speakers, normalize_labels
from app.services.speech.transcription import transcribe_window, whisper_parameters
from app.services.storage.local import LocalStorage
from app.services.storage.object_storage import ObjectStorage, ObjectStorageError
from app.services.video.ingestion import ProgressCallback
from app.services.workflow.ingestion_pipeline import EventEmitter, _throttled

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SpeechModels:

    whisper: LoadedWhisper
    aligner: Callable[[str], LoadedAligner]
    diarizer: Optional[Callable[[], Diarizer]] = None


def run_transcription(
    storage: LocalStorage,
    object_storage: ObjectStorage,
    models: SpeechModels,
    request: JobRequestMessage,
    emit: EventEmitter,
) -> JobUpdateEventSchema:
    project_id = str(request.project_id)
    scratch = (SPEECH_DIR, str(request.job_id))
    language = request.parameters.language

    def publish(**fields) -> JobUpdateEventSchema:
        event = JobUpdateEventSchema(job_id=request.job_id, attempt=request.attempt, **fields)
        emit(event)
        return event

    def advance(step: JobStepProcessingEnum) -> ProgressCallback:
        publish(status=JobStatusEnum.PROCESSING, step=step, step_progress=PROGRESS_MIN)
        return _throttled(lambda percent: publish(status=JobStatusEnum.PROCESSING, step=step, step_progress=percent))

    def fail(code: JobErrorCodeEnum, message: str) -> JobUpdateEventSchema:
        storage.delete_dir(project_id, *scratch)
        return publish(status=JobStatusEnum.FAILED, step_progress=PROGRESS_MIN, error_code=code, error_message=message)

    try:
        advance(JobStepProcessingEnum.INITIALIZING)
        if not request.audio_key:
            raise ValueError(ERROR_AUDIO_KEY_MISSING)
        aligner = models.aligner(language)
        wav_path = storage.path(project_id, *scratch, AUDIO_FILE)
        object_storage.get_file(project_id, request.audio_key, wav_path)

        report = advance(JobStepProcessingEnum.TRANSCRIBING)
        duration = audio_duration_seconds(wav_path)
        segments = []
        for window in iter_audio_windows(wav_path):
            offset = request.time_offset_seconds + window.start_seconds
            for segment in transcribe_window(models.whisper.model, window.samples, language):
                segments.append(build_segment(segment, align_segment(aligner, window.samples, segment), offset))
                report(PROGRESS_MAX * (window.start_seconds + segment.end) / duration)
        document = build_document(language, segments)
        status, diarization = _diarize(models, wav_path, request, advance)
        if diarization is not None:
            document = assign_speakers(document, diarization.turns)

        advance(JobStepProcessingEnum.PERSISTING_RESULTS)
        key = PurePosixPath(TRANSCRIPT_DIR, TRANSCRIPT_FILE).as_posix()
        document_path = storage.path(project_id, *scratch, TRANSCRIPT_FILE)
        document_path.write_text(document.model_dump_json())
        object_storage.put_file(project_id, key, document_path)
        diarization_key = None
        if diarization is not None:
            diarization_key = PurePosixPath(TRANSCRIPT_DIR, DIARIZATION_FILE).as_posix()
            diarization_path = storage.path(project_id, *scratch, DIARIZATION_FILE)
            diarization_path.write_text(diarization.model_dump_json())
            object_storage.put_file(project_id, diarization_key, diarization_path)
        output = _build_output(models, aligner, request, document, key, status, diarization, diarization_key)

        advance(JobStepProcessingEnum.CLEANING_UP)
    except MediaRejectedError as exc:
        return fail(exc.code, str(exc))
    except (ValueError, FileNotFoundError) as exc:
        return fail(JobErrorCodeEnum.INVALID_SOURCE, str(exc))
    except RuntimeError as exc:
        return fail(JobErrorCodeEnum.MODEL_UNAVAILABLE, str(exc))
    except ObjectStorageError:
        logger.exception(LOG_TRANSCRIPTION_FAILED, project_id)
        return fail(JobErrorCodeEnum.INTERNAL_ERROR, ERROR_STORAGE_UNAVAILABLE)
    except Exception:
        logger.exception(LOG_TRANSCRIPTION_FAILED, project_id)
        fail(JobErrorCodeEnum.INTERNAL_ERROR, ERROR_TRANSCRIPTION_INTERNAL)
        raise

    storage.delete_dir(project_id, *scratch)
    return publish(status=JobStatusEnum.COMPLETED, step_progress=PROGRESS_MAX, output=output.model_dump(mode=JSON_DUMP_MODE))


def transcription_parameters() -> Dict[str, Any]:
    return {
        **whisper_parameters(),
        PARAMETER_WINDOW_SECONDS: TRANSCRIPTION_WINDOW_SECONDS,
        PARAMETER_CUT_SEARCH_SECONDS: TRANSCRIPTION_CUT_SEARCH_SECONDS,
        PARAMETER_CUT_PAUSE_SECONDS: TRANSCRIPTION_CUT_PAUSE_SECONDS,
        PARAMETER_MAX_IDENTICAL_SEGMENTS: WHISPER_MAX_IDENTICAL_SEGMENTS,
        PARAMETER_ALIGNMENT_PAD_SECONDS: ALIGNMENT_PAD_SECONDS,
    }


def _diarize(
    models: SpeechModels,
    wav_path: Path,
    request: JobRequestMessage,
    advance: Callable[[JobStepProcessingEnum], ProgressCallback],
) -> Tuple[DiarizationStatusEnum, Optional[DiarizationDocument]]:
    if models.diarizer is None:
        return DiarizationStatusEnum.DISABLED, None
    report = advance(JobStepProcessingEnum.DIARIZING)
    try:
        diarizer = models.diarizer()
        turns = diarizer.diarize(wav_path, request.parameters.max_speakers, report)
    except RuntimeError:
        logger.exception(LOG_DIARIZATION_FAILED, request.project_id)
        return DiarizationStatusEnum.FAILED, None
    shifted = [_in_recording(turn, request.time_offset_seconds) for turn in turns]
    return DiarizationStatusEnum.DONE, DiarizationDocument(
        model_name=diarizer.name, model_revision=diarizer.revision, turns=normalize_labels(shifted)
    )


def _in_recording(turn: SpeakerTurn, offset_seconds: float) -> SpeakerTurn:
    return turn.model_copy(update={
        "start": round(offset_seconds + turn.start, TRANSCRIPT_TIME_DECIMALS),
        "end": round(offset_seconds + turn.end, TRANSCRIPT_TIME_DECIMALS),
    })


def _parameters(models: SpeechModels, request: JobRequestMessage) -> Dict[str, Any]:
    if models.diarizer is None:
        return transcription_parameters()
    return {
        **transcription_parameters(),
        PARAMETER_DIARIZATION_MAX_GAP_SECONDS: DIARIZATION_MAX_GAP_SECONDS,
        PARAMETER_MAX_SPEAKERS: request.parameters.max_speakers,
    }


def _build_output(
    models: SpeechModels,
    aligner: LoadedAligner,
    request: JobRequestMessage,
    document: TranscriptDocument,
    key: str,
    status: DiarizationStatusEnum,
    diarization: Optional[DiarizationDocument],
    diarization_key: Optional[str],
) -> TranscriptionOutput:
    words = [word for segment in document.segments for word in segment.words]
    labels = [word.speaker for word in words if word.speaker is not None]
    return TranscriptionOutput(
        transcript_key=key,
        language=document.language,
        model_name=models.whisper.name,
        model_revision=models.whisper.revision,
        alignment_model_name=aligner.name,
        alignment_model_revision=aligner.revision,
        parameters=_parameters(models, request),
        time_offset_seconds=request.time_offset_seconds,
        segment_count=len(document.segments),
        word_count=len(words),
        aligned_word_count=sum(word.aligned for word in words),
        diarization_status=status,
        diarization_model_name=diarization.model_name if diarization else None,
        diarization_model_revision=diarization.model_revision if diarization else None,
        diarization_key=diarization_key,
        speaker_count=len(set(labels)),
        labelled_word_count=len(labels),
    )
