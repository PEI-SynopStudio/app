import logging
import tempfile
import uuid
from pathlib import Path
from typing import Callable, Dict, Optional

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.config import (
    AUDIT_CLIP_PROPOSAL_COMPLETED_FIELDS,
    AUDIT_CLIP_PROPOSED_FIELDS,
    AUDIT_DETAIL_AI_GENERATED,
    AUDIT_DETAIL_CLIP_ID,
    AUDIT_DETAIL_ERROR_CODE,
    AUDIT_DETAIL_JOB_ID,
    AUDIT_DETAIL_LLM_MODEL,
    AUDIT_DETAIL_LLM_PROVIDER,
    AUDIT_DETAIL_PROMPT_VERSION,
    AUDIT_DETAIL_PROMPT_VERSIONS,
    AUDIT_DETAIL_SUBJECT_CRITERION,
    AUDIT_DETAIL_TOPIC_COUNT,
    CLIP_PROPOSALS_FILE,
    JSON_DUMP_MODE,
    LOG_CLIP_PROPOSALS_DROPPED,
    PROMPT_TOPIC_SEGMENTATION,
    REPLACEABLE_CLIP_STATUSES,
    AuditAction,
    JobStatusEnum,
    JobTypeEnum,
)
from app.database.models import Clip, Job, Topic, Transcript
from app.schemas.clips import ClipProposalDocument, ClipProposalOutput
from app.services.audit.audit import record_audit
from app.services.storage.object_storage import ObjectStorage

logger = logging.getLogger(__name__)


def record_clip_proposal_outcome(
    db: Session, job: Job, open_object_storage: Optional[Callable[[], ObjectStorage]] = None
) -> None:
    if job.job_type != JobTypeEnum.CLIP_PROPOSAL:
        return
    if job.status == JobStatusEnum.COMPLETED:
        _record_success(db, job, open_object_storage)
    elif job.status == JobStatusEnum.FAILED:
        record_audit(
            db,
            job.project_id,
            AuditAction.CLIP_PROPOSAL_FAILED,
            {AUDIT_DETAIL_JOB_ID: str(job.id), AUDIT_DETAIL_ERROR_CODE: job.error_code.value},
        )


def _record_success(db: Session, job: Job, open_object_storage: Callable[[], ObjectStorage]) -> None:
    output = ClipProposalOutput.model_validate(job.output)
    document = _load_document(open_object_storage(), str(job.project_id), output.proposals_key)
    if db.get(Transcript, document.transcript_id) is None:
        logger.warning(LOG_CLIP_PROPOSALS_DROPPED, job.id, document.transcript_id)
        return
    db.execute(delete(Clip).where(Clip.project_id == job.project_id, Clip.status.in_(REPLACEABLE_CLIP_STATUSES)))
    db.execute(delete(Topic).where(Topic.project_id == job.project_id))
    llm = {AUDIT_DETAIL_LLM_PROVIDER: document.llm.provider, AUDIT_DETAIL_LLM_MODEL: document.llm.model}
    topic_prompt = document.prompt_versions[PROMPT_TOPIC_SEGMENTATION]
    topic_ids = _add_topics(db, job, document, topic_prompt)
    record_audit(
        db,
        job.project_id,
        AuditAction.TOPICS_GENERATED,
        {
            AUDIT_DETAIL_JOB_ID: str(job.id),
            AUDIT_DETAIL_TOPIC_COUNT: len(document.topics),
            **llm,
            AUDIT_DETAIL_PROMPT_VERSION: topic_prompt,
        },
    )
    for proposal in document.clips:
        values = proposal.model_dump(mode=JSON_DUMP_MODE)
        clip = Clip(
            id=uuid.uuid4(),
            project_id=job.project_id,
            transcript_id=document.transcript_id,
            job_id=job.id,
            topic_id=topic_ids.get(proposal.topic_position),
            position=proposal.position,
            title=proposal.title,
            rationale=proposal.rationale,
            intervals=values["intervals"],
            duration_seconds=proposal.duration_seconds,
            warnings=values["warnings"],
            score=proposal.score,
            score_breakdown=values["score_breakdown"],
            options=document.options.model_dump(mode=JSON_DUMP_MODE),
            ai_generated=document.ai_generated,
            llm_provider=document.llm.provider,
            llm_model=document.llm.model,
            prompt_versions=document.prompt_versions,
        )
        db.add(clip)
        record_audit(
            db,
            job.project_id,
            AuditAction.CLIP_PROPOSED,
            {
                AUDIT_DETAIL_CLIP_ID: str(clip.id),
                AUDIT_DETAIL_JOB_ID: str(job.id),
                **proposal.model_dump(mode=JSON_DUMP_MODE, include=AUDIT_CLIP_PROPOSED_FIELDS),
                **llm,
                AUDIT_DETAIL_PROMPT_VERSIONS: document.prompt_versions,
                AUDIT_DETAIL_AI_GENERATED: document.ai_generated,
            },
        )
    completed = {
        AUDIT_DETAIL_JOB_ID: str(job.id),
        **output.model_dump(mode=JSON_DUMP_MODE, include=AUDIT_CLIP_PROPOSAL_COMPLETED_FIELDS),
    }
    if document.subject_criterion is not None:
        completed[AUDIT_DETAIL_SUBJECT_CRITERION] = document.subject_criterion.model_dump(mode=JSON_DUMP_MODE)
    record_audit(db, job.project_id, AuditAction.CLIP_PROPOSAL_COMPLETED, completed)


def _add_topics(db: Session, job: Job, document: ClipProposalDocument, prompt_version: str) -> Dict[int, uuid.UUID]:
    topic_ids = {}
    for topic in document.topics:
        row = Topic(
            id=uuid.uuid4(),
            project_id=job.project_id,
            transcript_id=document.transcript_id,
            job_id=job.id,
            position=topic.position,
            first_sentence=topic.first_sentence,
            last_sentence=topic.last_sentence,
            first_word=topic.first_word,
            last_word=topic.last_word,
            start_seconds=topic.start,
            end_seconds=topic.end,
            title=topic.title,
            summary=topic.summary,
            ai_generated=document.ai_generated,
            llm_provider=document.llm.provider,
            llm_model=document.llm.model,
            prompt_version=prompt_version,
        )
        db.add(row)
        topic_ids[topic.position] = row.id
    db.flush()
    return topic_ids


def _load_document(object_storage: ObjectStorage, project_id: str, key: str) -> ClipProposalDocument:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / CLIP_PROPOSALS_FILE
        object_storage.get_file(project_id, key, path)
        return ClipProposalDocument.model_validate_json(path.read_bytes())
