import logging
from collections import Counter
from pathlib import PurePosixPath
from typing import Dict, List, Sequence

from app.core.config import (
    CLIP_PROPOSALS_FILE,
    CLIP_TRANSCRIPT_FILE,
    CLIPS_DIR,
    ERROR_CLIP_PROPOSAL_INTERNAL,
    ERROR_CLIP_TRANSCRIPT_KEY_MISSING,
    ERROR_LLM_UNAVAILABLE,
    ERROR_STORAGE_UNAVAILABLE,
    JSON_DUMP_MODE,
    LOG_CLIP_PROPOSAL_COMPLETED,
    LOG_CLIP_PROPOSAL_FAILED,
    PROGRESS_MAX,
    PROGRESS_MIN,
    TRANSCRIPT_TIME_DECIMALS,
    DiscardReasonEnum,
    JobErrorCodeEnum,
    JobStatusEnum,
    JobStepProcessingEnum,
    get_settings,
)
from app.schemas.clips import ClipCandidate, ClipProposalDocument, ClipProposalOutput, DiscardedCandidate
from app.schemas.job import JobRequestMessage, JobUpdateEventSchema
from app.schemas.transcript import TranscriptDocument
from app.services.clips.candidates import propose_candidates
from app.services.clips.ranking import rank_clips
from app.services.clips.rating import rate_clips
from app.services.clips.sentences import build_sentences
from app.services.clips.subject import describe_subject, keep_on_subject, subject_requested
from app.services.clips.topics import segment_topics
from app.services.clips.validation import validate_candidates
from app.services.llm.client import LLMClient
from app.services.llm.errors import LLMInvalidResponseError, LLMUnavailableError
from app.services.llm.provider import LLMProvider
from app.services.storage.local import LocalStorage
from app.services.storage.object_storage import ObjectStorage, ObjectStorageError
from app.services.video.ingestion import ProgressCallback
from app.services.workflow.ingestion_pipeline import EventEmitter

logger = logging.getLogger(__name__)


# Runs topics, candidates, validation and ranking on a transcript snapshot and stores the clip proposals.
# Source: docs/llm-contract.md section 11.3 (T4.16b; FR10, FR11, FR16, FR18).
def run_clip_proposal(
    storage: LocalStorage,
    object_storage: ObjectStorage,
    provider: LLMProvider,
    request: JobRequestMessage,
    emit: EventEmitter,
) -> JobUpdateEventSchema:
    """With CLIP_RANKING_ENABLED off, clips keep video order and ranking_clips is not reported. Without a subject,
    understanding_request is not reported and no candidate is discarded as off_subject."""
    project_id = str(request.project_id)
    scratch = (CLIPS_DIR, str(request.job_id))
    options = request.parameters.options

    def publish(**fields) -> JobUpdateEventSchema:
        event = JobUpdateEventSchema(job_id=request.job_id, attempt=request.attempt, **fields)
        emit(event)
        return event

    def advance(step: JobStepProcessingEnum) -> ProgressCallback:
        publish(status=JobStatusEnum.PROCESSING, step=step, step_progress=PROGRESS_MIN)
        # Each report follows an LLM call of several seconds, so none is throttled.
        return lambda percent: publish(status=JobStatusEnum.PROCESSING, step=step, step_progress=percent)

    def fail(code: JobErrorCodeEnum, message: str) -> JobUpdateEventSchema:
        storage.delete_dir(project_id, *scratch)
        return publish(status=JobStatusEnum.FAILED, step_progress=PROGRESS_MIN, error_code=code, error_message=message)

    try:
        advance(JobStepProcessingEnum.INITIALIZING)
        if not request.transcript_key:
            raise ValueError(ERROR_CLIP_TRANSCRIPT_KEY_MISSING)
        snapshot_path = storage.path(project_id, *scratch, CLIP_TRANSCRIPT_FILE)
        object_storage.get_file(project_id, request.transcript_key, snapshot_path)
        document = TranscriptDocument.model_validate_json(snapshot_path.read_text())
        sentences = build_sentences(document)
        llm = LLMClient(provider)

        topics = segment_topics(llm, sentences, document.language, advance(JobStepProcessingEnum.SEGMENTING_TOPICS))

        criterion = None
        if subject_requested(options):
            advance(JobStepProcessingEnum.UNDERSTANDING_REQUEST)
            criterion = describe_subject(llm, topics, options, document.language)

        report = advance(JobStepProcessingEnum.PROPOSING_CLIPS)
        proposed: List[ClipCandidate] = []
        for done, topic in enumerate(topics, start=1):
            proposed += propose_candidates(llm, topic, sentences, options, document.language, criterion)
            report(PROGRESS_MAX * done / len(topics))
        candidates, off_subject = keep_on_subject(proposed)

        advance(JobStepProcessingEnum.VALIDATING_CLIPS)
        validation = validate_candidates(candidates, sentences, topics, options)
        ratings = None
        if get_settings().clip_ranking_enabled:
            advance(JobStepProcessingEnum.RANKING_CLIPS)
            ratings = rate_clips(llm, validation.clips, sentences, options, document.language, criterion)
        ranking = rank_clips(validation.clips, ratings, options)

        advance(JobStepProcessingEnum.PERSISTING_RESULTS)
        proposals = ClipProposalDocument(
            transcript_id=request.parameters.transcript_id,
            options=options,
            subject_criterion=criterion,
            llm=llm.info,
            prompt_versions=_prompt_versions(llm),
            topics=topics,
            clips=ranking.clips,
            discarded=off_subject + validation.discarded + ranking.discarded,
        )
        key = PurePosixPath(CLIPS_DIR, str(request.job_id), CLIP_PROPOSALS_FILE).as_posix()
        proposals_path = storage.path(project_id, *scratch, CLIP_PROPOSALS_FILE)
        proposals_path.write_text(proposals.model_dump_json())
        object_storage.put_file(project_id, key, proposals_path)
        output = _build_output(llm, proposals, key, len(proposed))

        advance(JobStepProcessingEnum.CLEANING_UP)
    except LLMUnavailableError:
        logger.exception(LOG_CLIP_PROPOSAL_FAILED, project_id)
        return fail(JobErrorCodeEnum.MODEL_UNAVAILABLE, ERROR_LLM_UNAVAILABLE)
    except LLMInvalidResponseError as exc:
        return fail(JobErrorCodeEnum.LLM_INVALID_RESPONSE, str(exc))
    except (ValueError, FileNotFoundError) as exc:
        return fail(JobErrorCodeEnum.INVALID_SOURCE, str(exc))
    except ObjectStorageError:
        logger.exception(LOG_CLIP_PROPOSAL_FAILED, project_id)
        return fail(JobErrorCodeEnum.INTERNAL_ERROR, ERROR_STORAGE_UNAVAILABLE)
    except Exception:
        logger.exception(LOG_CLIP_PROPOSAL_FAILED, project_id)
        fail(JobErrorCodeEnum.INTERNAL_ERROR, ERROR_CLIP_PROPOSAL_INTERNAL)
        raise

    storage.delete_dir(project_id, *scratch)
    logger.info(
        LOG_CLIP_PROPOSAL_COMPLETED,
        request.job_id,
        output.topic_count,
        output.candidate_count,
        output.clip_count,
        {reason.value: count for reason, count in output.discarded_count.items()},
        output.llm_call_count,
        output.llm_seconds,
    )
    return publish(status=JobStatusEnum.COMPLETED, step_progress=PROGRESS_MAX, output=output.model_dump(mode=JSON_DUMP_MODE))


def _prompt_versions(llm: LLMClient) -> Dict[str, str]:
    """The version of every prompt the job sent, taken from its calls."""
    return {call.prompt_name: call.prompt_version for call in llm.calls}


def _build_output(
    llm: LLMClient, proposals: ClipProposalDocument, key: str, candidate_count: int
) -> ClipProposalOutput:
    return ClipProposalOutput(
        proposals_key=key,
        transcript_id=proposals.transcript_id,
        topic_count=len(proposals.topics),
        candidate_count=candidate_count,
        clip_count=len(proposals.clips),
        discarded_count=_discarded_count(proposals.discarded),
        llm=proposals.llm,
        prompt_versions=proposals.prompt_versions,
        llm_call_count=len(llm.calls),
        llm_seconds=round(sum(call.duration_seconds for call in llm.calls), TRANSCRIPT_TIME_DECIMALS),
    )


def _discarded_count(discarded: Sequence[DiscardedCandidate]) -> Dict[DiscardReasonEnum, int]:
    """Every reason, with 0 when no candidate was discarded for it."""
    counts = Counter(item.reason for item in discarded)
    return {reason: counts[reason] for reason in DiscardReasonEnum}
