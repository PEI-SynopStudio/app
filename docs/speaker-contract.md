# Speaker identification and diarization contract (FR05)

Contract between **T4.8 – Speaker diarization** (Murilo) and **T4.9 – Transcript API** (Tomás), with the parts of
clip generation that read speakers (`docs/llm-contract.md`, David and Murilo). It fixes the formats, names, file owners
and rules, so both tasks can be built apart and still fit. State on 8 Dec.

Changing anything marked as contract here needs a contract pull request approved by Murilo and Tomás, and by David
when it touches `docs/llm-contract.md` (sections 5, 8 and 15 below).

## How to read this document

- **Proposal** until the approval table at the end is filled in. Section 18 lists the decisions the team still has to
  take; until then the proposed value applies.
- Names in `code` are the exact names to use in code and in `config.py`.
- "Label" is the identifier of a speaker (`SPEAKER_01`); "name" is what a user typed for it (`Ana Silva`). They are
  never the same field.

## 1. Rules this contract guarantees

| Rule | How | Source |
| --- | --- | --- |
| Diarization never changes the words | It only adds a `speaker` label to each word; text, position and times stay. Clips stay valid | FR11 |
| Who spoke when, with turn-taking and overlap | pyannote.audio diarization over the whole recording; each word takes the speaker it overlaps most | FR05 |
| Speaker names can be corrected | `PATCH` renames a label; the name lives apart from the label | FR05, NFR "manual correction possible" |
| Every AI result and every user change is recorded | The diarization model goes to the `transcription.completed` audit entry; every rename has its own entry with the old and the new name | FR18 |
| Renaming never moves sentences or clips | Sentence boundaries compare labels, never names | FR11 |
| No voice biometrics | Speaker embeddings stay in the worker's memory for one recording; they are never stored, logged or compared across recordings | MS3 §1.1 |
| Nothing runs outside the project's machines | The model runs locally in the speech worker; audio is never sent to a third-party service | MS3 §1.1 |
| Everything works without diarization | `speaker` is `null`, the speaker list is empty and prompts have no speakers | — |

## 2. End-to-end flow

1. The API queues a transcription job (unchanged trigger). `submit_transcription` adds the speaker count hint from
   the project (section 7.4); the worker never reads PostgreSQL.
2. The speech worker transcribes and aligns the words (`TRANSCRIBING`, unchanged).
3. If `DIARIZATION_ENABLED`, the worker runs `DIARIZING`: the `Diarizer` returns speaker turns for the whole WAV, the
   labels are renumbered by first appearance (section 6.3) and each word gets a speaker (section 6.4).
4. `PERSISTING_RESULTS` writes `transcript/transcript.json` (words with `speaker`) and `transcript/diarization.json`
   (the turns) to object storage, and reports the diarization model and the speaker count in `TranscriptionOutput`.
5. The API stores the words with their speaker, one `transcript_speakers` row per label, and the diarization model on
   the transcript (`transcription_results.py`).
6. `GET /projects/{id}/transcript` shows each word's and sentence's label, plus the speaker list with their names.
   `PATCH /projects/{id}/transcript/speakers/{label}` renames one (T4.9c).
7. Clip proposals: the snapshot carries the labels; `build_sentences` ends a sentence when the speaker changes and
   the prompts show the label (section 9).

## 3. Division of work and file ownership

Each person edits only their own files. Shared lines in `config.py` follow section 15. Only Murilo creates the
Alembic migration for speakers.

| Area | File | Owner | Task |
| --- | --- | --- | --- |
| Contract | `docs/speaker-contract.md` | Murilo and Tomás | contract |
| Speech formats | `backend/app/schemas/transcript.py` (`SpeakerTurn`, `DiarizationDocument`, `TranscriptWord.speaker`, `TranscriptionOutput` fields) | contract PR | contract |
| Job parameters | `backend/app/schemas/job.py` (`TranscriptionParams.max_speakers`) | contract PR | contract |
| Diarizer interface | `backend/app/services/speech/diarization.py` | Murilo | T4.8 |
| pyannote implementation (the only file that imports pyannote) | `backend/app/services/speech/pyannote_diarizer.py` | Murilo | T4.8 |
| Word assignment and labels | `backend/app/services/speech/speakers.py` | Murilo | T4.8 |
| Model loading | `backend/app/services/speech/models.py` (`load_diarizer`) | Murilo | T4.8 |
| Pipeline step | `backend/app/services/workflow/transcription_pipeline.py`, `backend/app/workers/speech_worker.py` | Murilo | T4.8 |
| Speaker hint | `backend/app/services/workflow/submission.py` (`submit_transcription`) | Murilo | T4.8 |
| Database | `backend/app/database/models/transcript.py` (`TranscriptSpeaker`, new columns), `models/__init__.py`, the migration | Murilo | T4.8 |
| Storing results | `backend/app/services/workflow/transcription_results.py` | Murilo | T4.8 |
| Sentence rule 4 | `backend/app/services/clips/sentences.py` | Murilo (contract PR, David reviews) | T4.8 |
| Deployment | `backend/requirements.txt`, `docker-compose.yml` (`speech-worker`), `.env.example` | Murilo (team OK for the dependency) | T4.8 |
| Transcript API formats | `backend/app/schemas/transcript_api.py` | Tomás | T4.9 |
| Transcript service and API | `backend/app/services/transcripts/transcripts.py`, `backend/app/api/transcripts.py`, `api/errors.py` mappings | Tomás | T4.9 |
| Evaluation dataset (speaker annotations) | T4.26 dataset files | Tomás | T4.26 |
| Speaker accuracy measurement | T4.27 script | Murilo | T4.27 |
| Tests | `test_speech_speakers.py`, `test_speech_diarization_real.py`, `tests/fake_diarizer.py`, diarization cases in `test_transcription_pipeline.py`, `test_transcription_results.py`, `test_clip_sentences.py`, `test_migrations.py` | Murilo | T4.8 |
| Tests | speaker cases in `test_api_transcripts.py` | Tomás | T4.9c |

**One cross-owner line:** `_word` in `transcripts.py` (Tomás) must pass `speaker=word.speaker` as soon as the column
exists, or the clip snapshot loses the speakers. It goes in the T4.8 database PR, reviewed by Tomás (section 20).

## 4. Naming

| Term | Meaning | In code |
| --- | --- | --- |
| Turn | A stretch of time in which one speaker talks, as the diarization returns it | `SpeakerTurn` |
| Label | Stable identifier of a speaker inside one transcript: `SPEAKER_01`, `SPEAKER_02`, ... by first appearance | `speaker` on words, sentences and turns; `label` in `transcript_speakers` |
| Name | What the user typed for a label; `null` until renamed | `name` in `transcript_speakers` |
| Speaker | One row of `transcript_speakers`: a label, its name and its word count | `TranscriptSpeaker` |

- A label belongs to one transcript. `SPEAKER_01` in two projects are unrelated people.
- Times are seconds in the original recording, as `float` with 3 decimals (`TRANSCRIPT_TIME_DECIMALS`), like the words.

## 5. Diarization step (T4.8)

### 5.1 Library and model

- **Library:** `pyannote.audio`, already named in `docs/architecture.md` ("Audio and Speech"). New dependency: needs
  the team's OK (section 18).
- **Model (proposal):** `pyannote/speaker-diarization-community-1` (pyannote.audio 4.x). Fallback:
  `pyannote/speaker-diarization-3.1`. Before the OK, Murilo confirms in a throwaway container: the licence of the model,
  the Hugging Face gating (accepting its conditions), and that the version installs with our `torch` (CPU index),
  `transformers` and `huggingface-hub` pins without changing them.
- **Model name and revision** are recorded like the Whisper ones: `diarization_model_name` is the configured name,
  `diarization_model_revision` the snapshot folder name (`models.py` already does this for wav2vec2).

### 5.2 Loading

- `load_diarizer()` in `models.py`, cached with `lru_cache` like `load_whisper`, downloading into `SPEECH_MODELS_DIR`
  (`speech_models` volume) and moving the model to `WHISPER_DEVICE`.
- The Hugging Face token (`HF_TOKEN`) is only needed for the first download. It lives in `.env`, is never logged, never
  committed and never passed to any other service.
- The speech worker loads the diarizer at start-up only when `DIARIZATION_ENABLED`. A load error is a
  `RuntimeError` with `ERROR_DIARIZATION_MODEL_UNAVAILABLE`, handled as in section 5.6.

### 5.3 Interface (`backend/app/services/speech/diarization.py`)

```python
class Diarizer(Protocol):
    name: str
    revision: str

    def diarize(self, wav_path: Path, max_speakers: Optional[int], progress: ProgressCallback) -> List[SpeakerTurn]:
        """Turns of the whole WAV, in seconds from the start of the file, with the raw labels of the model."""
```

- Runs once over the whole normalized WAV (16 kHz mono), not per transcription window: speakers must keep the same
  label across the whole recording.
- Returns raw labels (whatever the model calls them). `speakers.py` renumbers them (section 6.3).
- `progress` reports 0–100 inside `DIARIZING`, throttled like the other steps.
- Raises `RuntimeError` with `ERROR_DIARIZATION_FAILED` when the model fails; never returns partial turns.

### 5.4 Speaker count hint

- `TranscriptionParams.max_speakers` (section 7.4) is set by the API from the project:
  `min(len(project.speakers) + DIARIZATION_EXTRA_SPEAKERS, DIARIZATION_MAX_SPEAKERS)`. The extra speakers cover a
  moderator or questions from the audience who are not in the project's list.
- The worker passes it to the model as an upper bound only, never as the exact number.

### 5.5 Time offset

The WAV starts at 0, but a ranged import starts at `request.time_offset_seconds` in the original recording. The
pipeline adds the offset to every turn before assigning words and before writing `diarization.json`.

### 5.6 Failures

| Case | Result |
| --- | --- |
| `DIARIZATION_ENABLED` is false | No `DIARIZING` step; `diarization_status = disabled`; words without speaker |
| Model cannot be loaded or diarization fails | The transcript is still saved without speakers; `diarization_status = failed`; the error is logged with `LOG_DIARIZATION_FAILED`; the job completes |
| No turns at all (silence, music) | `diarization_status = done`, `speaker_count = 0` |

Rationale: a transcript without speakers is still useful, and a diarization error must not cost a long transcription.
The interface shows the status, so missing speakers are never silent.

## 6. Speakers on words (`backend/app/services/speech/speakers.py`, T4.8)

Pure functions, no model: they are tested without pyannote.

### 6.1 `assign_speakers(document, turns) -> TranscriptDocument`

Returns a copy of the document where every word has `speaker` set; nothing else changes.

### 6.2 Rule for one word

1. For each label, add up the overlap between the word `[start, end]` and that label's turns.
2. The word takes the label with the largest overlap. A tie goes to the label whose turn starts first.
3. With no overlap, the word takes the label of the nearest turn if it is at most `DIARIZATION_MAX_GAP_SECONDS` away
   (word edges to turn edges). A word with `start == end` is a point.
4. Otherwise the word keeps `speaker = None`.

Unaligned words (`aligned = False`) follow the same rule with their estimated times. The words and turns are both
sorted by time, so one sweep is enough (linear in words + turns, important for 4 h recordings).

### 6.3 `normalize_labels(turns) -> List[SpeakerTurn]`

Renumbers the raw labels by first appearance: the first speaker heard is `SPEAKER_01`
(`SPEAKER_LABEL_FORMAT.format(number=...)`, starting at `FIRST_SPEAKER_NUMBER`). Turns are sorted by `start`, then
`end`. The result is deterministic for the same model output.

## 7. Data formats

### 7.1 `backend/app/schemas/transcript.py` (contract PR)

```python
SpeakerLabel = Annotated[str, Field(pattern=SPEAKER_LABEL_PATTERN)]


class SpeakerTurn(BaseModel):
    speaker: str  # raw label from the model before normalize_labels, SpeakerLabel after
    start: Seconds
    end: Seconds
    # validator: end > start (ERROR_TRANSCRIPT_TIME_ORDER)


class DiarizationDocument(BaseModel):
    """transcript/diarization.json: the turns after normalize_labels and the time offset."""

    model_name: str
    model_revision: str
    turns: list[SpeakerTurn]


class TranscriptWord(_TimedText):
    aligned: bool
    speaker: Optional[SpeakerLabel] = None  # new
```

`TranscriptDocument` itself does not change: the speakers travel on the words. Old documents without `speaker` stay
valid (default `None`).

### 7.2 `TranscriptionOutput` (new fields, all with defaults so old outputs stay valid)

| Field | Type | Meaning |
| --- | --- | --- |
| `diarization_status` | `DiarizationStatusEnum` (default `disabled`) | `done`, `disabled` or `failed` |
| `diarization_model_name` | `Optional[str]` | `None` unless `done` |
| `diarization_model_revision` | `Optional[str]` | `None` unless `done` |
| `diarization_key` | `Optional[str]` | `transcript/diarization.json`, `None` unless `done` |
| `speaker_count` | `Count` (default 0) | number of distinct labels on the words |
| `labelled_word_count` | `Count` (default 0) | words with a speaker |

The diarization parameters (`DIARIZATION_MAX_GAP_SECONDS`, the hint) go into `parameters`, like the Whisper ones.

### 7.3 Object storage

| Key | Content | Lifetime |
| --- | --- | --- |
| `transcript/transcript.json` | `TranscriptDocument`, words with `speaker` | until the project is deleted; never rewritten |
| `transcript/diarization.json` | `DiarizationDocument` | same; used by T4.27 and to rebuild speakers |

### 7.4 `TranscriptionParams` (contract PR)

```python
    max_speakers: Optional[int] = Field(default=None, ge=FIRST_SPEAKER_NUMBER)
```

Set by the API, never by a client (the request body of `POST /transcription` stays empty).

## 8. Sentences (`backend/app/services/clips/sentences.py`, T4.8)

`docs/llm-contract.md` §5.1 already reserves this. Exact wording for the contract PR:

- **Rule 4:** a sentence ends after a word when the next word has a different speaker **and both have one**. A word
  without speaker never ends a sentence, so unassigned words do not split sentences into fragments.
- **`Sentence.speaker`:** the label of the first word of the sentence that has one; `None` if none has.

Sentence numbers of a transcript only change when that transcript is diarized. A transcript is diarized once, when it
is made, so existing clips never see their sentence numbers move.

## 9. Prompts

- `format_sentences` already uses `PROMPT_SENTENCE_LINE` when `Sentence.speaker` is set:
  `[42] (12:03, 4s) SPEAKER_01: Inflation in 2024 ...`. No new prompt version is needed for that line.
- **v1 shows labels, not names.** The clip snapshot is a `TranscriptDocument` and has no names. Names in prompts are
  an open point (section 21).
- Any prompt text that mentions speakers is a new prompt version and is run on the VM before merge, with the log lines
  in the PR (rule of the parallel tasks document).

## 10. Persistence (T4.8, Murilo)

### 10.1 Changes

| Table | Column | Type | Notes |
| --- | --- | --- | --- |
| `transcripts` | `diarization_status` | enum string (`enum_type`) | default `disabled`; existing rows `disabled` |
| `transcripts` | `diarization_model_name` | `String(MODEL_NAME_MAX_LENGTH)`, null | |
| `transcripts` | `diarization_model_revision` | `String(MODEL_REVISION_MAX_LENGTH)`, null | |
| `transcripts` | `diarization_key` | `String(STORAGE_KEY_MAX_LENGTH)`, null | |
| `transcripts` | `speaker_count` | int | default 0 |
| `transcript_words` | `speaker` | `String(SPEAKER_LABEL_MAX_LENGTH)`, null | |
| `transcript_speakers` (new, `TABLE_TRANSCRIPT_SPEAKERS`) | `id` | UUID | primary key |
| | `transcript_id` | FK `transcripts.id`, `ondelete=CASCADE` | indexed |
| | `label` | `String(SPEAKER_LABEL_MAX_LENGTH)` | unique with `transcript_id` |
| | `name` | `String(PROJECT_AUTHOR_MAX_LENGTH)`, null | set only by a rename |
| | `position` | int | order of first appearance, from 0 |
| | `word_count` | int | words with this label |

Model: `TranscriptSpeaker` in `database/models/transcript.py`, with `Transcript.speakers` ordered by `position`.

### 10.2 Migration

One migration, by Murilo, after whatever is head when it merges (today `0012_topics_and_clips`). Whoever merges second
renumbers and changes `down_revision`. Announce it in the group when it is created.

### 10.3 `transcription_results.py`

- Copies `speaker` onto every `TranscriptWord` row.
- Creates one `TranscriptSpeaker` per label, in order of first appearance, with its `word_count`.
- Copies the diarization fields of `TranscriptionOutput` onto the transcript.
- Raises `ValueError` (like `ERROR_TRANSCRIPT_COUNT_MISMATCH`) if the labels on the words do not match
  `speaker_count` and `labelled_word_count`.

## 11. Audit log (FR18)

| Action | When | `details` | Owner |
| --- | --- | --- | --- |
| `transcription.completed` (exists) | Transcript stored | add `diarization_status`, `diarization_model_name`, `diarization_model_revision`, `speaker_count` to `AUDIT_TRANSCRIPTION_FIELDS` | Murilo |
| `transcript.speaker_renamed` (new, `AuditAction.TRANSCRIPT_SPEAKER_RENAMED`) | A user renames a speaker | `transcript_id`, `speaker_label`, `old_name`, `new_name` | Tomás |

The audit entry is written in the same commit as the change; the same name again records nothing (pattern of
`review_clip` and `correct_word`).

## 12. API (T4.9c, Tomás)

### 12.1 `GET /projects/{id}/transcript`

Adds to the current response (state in section 22):

```json
{
  "diarization_status": "done",
  "speaker_count": 2,
  "speakers": [
    { "label": "SPEAKER_01", "name": "Ana Silva", "position": 0, "word_count": 3120 },
    { "label": "SPEAKER_02", "name": null, "position": 1, "word_count": 845 }
  ]
}
```

- Words and sentences keep `speaker` as the **label**. The interface shows the name from `speakers`, or a default
  such as "Orador 1" when `name` is `null` (T4.10, Daniel).
- `speakers` is the whole list, also when `start`/`end` filter the segments.
- `TranscriptWordResponse` stops declaring `speaker` and inherits it from `TranscriptWord`.

### 12.2 `PATCH /projects/{id}/transcript/speakers/{label}`

| Item | Value |
| --- | --- |
| Body | `{"name": "Ana Silva"}`; only `name` (`extra="forbid"`); the `SpeakerName` type of `schemas/project.py`, whitespace stripped |
| Answer | `200` with the speaker (`label`, `name`, `position`, `word_count`) |
| Unknown label in the latest transcript | `404` (`TranscriptSpeakerNotFoundError`, `ERROR_TRANSCRIPT_SPEAKER_NOT_FOUND`) |
| Label not matching `SPEAKER_LABEL_PATTERN`, empty or too long name | `422` |
| Name already used by another speaker of the transcript, ignoring case | `409` (`TranscriptSpeakerNameTakenError`, `ERROR_TRANSCRIPT_SPEAKER_NAME_TAKEN`); the `detail` names that speaker |
| Access | `401` without session, `404` for another user's project (`require_project_access`) |
| Effect | Changes only `transcript_speakers.name`; never the label, the words, the stored files or the clips |
| Audit | `transcript.speaker_renamed` (section 11) |

The project already lists the speakers' names (`Project.speakers`, FR01); the interface offers them as suggestions.
Diarization never guesses names.

Names are unique within a transcript, so the interface can always tell the speakers apart. When diarization splits one
person into two labels, the user gives them different names. On a `409` the interface (T4.10) fills the field with the
name and the next free number in brackets, such as "Ana Silva (2)", for the user to confirm or change; the backend
never numbers names itself.

### 12.3 Out of scope

Moving words or a stretch of time to another speaker (correcting the attribution). If the team wants it for
"manual correction possible", it is a new task with its own endpoint and audit action.

## 13. Job progress

| Step | `JOB_STEP_LABELS[TRANSCRIPTION]` | `JOB_STEP_WEIGHTS[TRANSCRIPTION]` |
| --- | --- | --- |
| `INITIALIZING` | unchanged | (0, 5) |
| `TRANSCRIBING` | unchanged | (5, 65) — was (5, 90) |
| `DIARIZING` (exists in `JobStepProcessingEnum`) | "Identifying the speakers" | (65, 90) |
| `PERSISTING_RESULTS` | unchanged | (90, 95) |
| `CLEANING_UP` | unchanged | (95, 100) |

With diarization disabled the progress jumps from 65 to 90. Transcription still cannot be cancelled; diarization adds
nothing to cancel.

## 14. Privacy and legal

- Speaker embeddings (voice fingerprints) exist only in the worker's memory while one recording is diarized. They are
  never written to disk, object storage, the database or the logs, and voices are never compared across recordings or
  projects. That would be biometric identification, which MS3 does not allow (§1.1 lists videos and audio only "for
  processing").
- Labels are anonymous. Names come only from the user.
- Deleting a project or account removes `transcript_speakers` and the words by cascade, and `diarization.json` with the
  project's objects (`delete_project`).
- The audit keeps old and new names for 12 months after deletion (editorial record). Speaker names are personal data:
  section 18 asks the team to confirm this.
- `LLM_LOG_CONTENT` logs are already never committed; they now may hold labels, never names.

## 15. `config.py` additions

### 15.1 Section "Speaker diarization (T4.8)" (Murilo)

Settings (environment, default next to them): `DIARIZATION_ENABLED` (`false`), `DIARIZATION_MODEL`
(`pyannote/speaker-diarization-community-1`), `HF_TOKEN` (no default, optional).

Constants: `DIARIZATION_MAX_GAP_SECONDS = 0.5`, `DIARIZATION_EXTRA_SPEAKERS = 2`, `DIARIZATION_MAX_SPEAKERS = 10`,
`FIRST_SPEAKER_NUMBER = 1`, `SPEAKER_LABEL_FORMAT = "SPEAKER_{number:02d}"`, `SPEAKER_LABEL_PATTERN = r"^SPEAKER_\d{2}$"`,
`SPEAKER_LABEL_MAX_LENGTH = 16`, `DIARIZATION_FILE = "diarization.json"`, `DiarizationStatusEnum` (`done`, `disabled`,
`failed`), `TABLE_TRANSCRIPT_SPEAKERS = "transcript_speakers"`, `PARAMETER_DIARIZATION_MAX_GAP_SECONDS`,
`PARAMETER_MAX_SPEAKERS`, `ERROR_DIARIZATION_MODEL_UNAVAILABLE`, `ERROR_DIARIZATION_FAILED`, `LOG_DIARIZATION_FAILED`.

### 15.2 Section "Transcript corrections (T4.9; FR18)" (Tomás, already exists)

Adds: `TRANSCRIPT_SPEAKER_ROUTE = "/{project_id}/transcript/speakers/{label}"`, `ERROR_TRANSCRIPT_SPEAKER_NOT_FOUND`,
`ERROR_TRANSCRIPT_SPEAKER_NAME_TAKEN`, `AUDIT_DETAIL_SPEAKER_LABEL`, `AUDIT_DETAIL_OLD_NAME`, `AUDIT_DETAIL_NEW_NAME`.

### 15.3 Shared lines (contract PR)

- New line at the end of `AuditAction`: `TRANSCRIPT_SPEAKER_RENAMED = "transcript.speaker_renamed"`.
- New line in `JOB_STEP_LABELS[JobTypeEnum.TRANSCRIPTION]` for `DIARIZING`.
- Edited lines (this is why they go in the contract PR): `JOB_STEP_WEIGHTS[JobTypeEnum.TRANSCRIPTION]` (section 13)
  and `AUDIT_TRANSCRIPTION_FIELDS` (section 11).

## 16. Configuration and deployment

- `backend/requirements.txt`: `pyannote.audio` (version pinned after the check in 5.1). Rebuild `backend`,
  `ingestion-worker` and `speech-worker` images.
- `docker-compose.yml`, `speech-worker` service: `DIARIZATION_ENABLED`, `DIARIZATION_MODEL`, `HF_TOKEN` from `.env`.
- `.env.example`: the three variables, `HF_TOKEN=` empty, with a comment on accepting the model's conditions on
  Hugging Face.
- README, section on the VM: how to download the model once into the `speech_models` volume.
- Development machines and CI keep `DIARIZATION_ENABLED=false`; nothing downloads the model there.

## 17. Tests

| Test | What | No model needed |
| --- | --- | --- |
| `test_speech_speakers.py` | `assign_speakers` (largest overlap, tie, gap, no speaker, point words, unaligned words) and `normalize_labels` (order, determinism) | yes |
| `tests/fake_diarizer.py` | `FakeDiarizer` returning scripted turns, like `FakeLLMProvider` | — |
| `test_transcription_pipeline.py` | `DIARIZING` events, words with speakers, `diarization.json`, the time offset, disabled and failed paths | yes |
| `test_transcription_results.py` | speakers stored, `transcript_speakers` rows, count mismatch, old outputs without the new fields | yes |
| `test_clip_sentences.py` | rule 4 and `Sentence.speaker` | yes |
| `test_migrations.py` | the new migration upgrades and downgrades | yes |
| `test_api_transcripts.py` (Tomás) | `speakers` and `diarization_status` in `GET`; rename, audit, same name, name taken (`409`), `404`/`422`/`401` | yes |
| `test_speech_diarization_real.py` | marker `diarization`, runs only when `TEST_DIARIZATION_MODEL` is set, never in CI; prints the turns of a short real recording | no |

The marker is registered in `conftest.py` next to `llm`.

## 18. Decisions the team must approve

| # | Decision | Proposal |
| --- | --- | --- |
| 1 | Is T4.8 done at all (it is Extra)? | Team decides. If not, the speaker criteria leave T4.9 and the `speaker: null` field stays |
| 2 | New dependency `pyannote.audio` and the model | `community-1`, after the check in 5.1 (licence, gating, version pins) |
| 3 | Hugging Face account and token for the VM | One project account; token only in the VM's `.env` |
| 4 | Diarization inside the transcription job | Yes, as step `DIARIZING` (no new job type, queue or worker) |
| 5 | Diarization failure | Save the transcript without speakers, status `failed` (section 5.6) |
| 6 | Label format | `SPEAKER_01`, by first appearance |
| 7 | Speaker count hint | Upper bound from `Project.speakers` + 2, at most 10 |
| 8 | Names in the audit kept 12 months after deletion | Yes, as an editorial record; confirm against MS3 |
| 9 | T4.26 dataset annotates who spoke when | Yes, so T4.27 can measure the NFR |

## 19. Evaluation and performance

- **Accuracy (T4.27, NFR "≥ 90% for up to 6 speakers"):** word-level speaker accuracy on the T4.26 dataset, after
  mapping our labels to the annotated speakers in the way that gives the most matches. It needs no extra dependency.
  Results come from the VM.
- **Speed (T4.28, NFR "≤ 5 min per hour of footage"):** time of `DIARIZING` per hour of audio on the VM's CPU, reported
  apart from `TRANSCRIBING`. This is the main risk of T4.8: if it is too slow on CPU, the report says so with the
  measured numbers.

## 20. Delivery order

1. Team decisions 1–3 (section 18). Nothing below starts before decision 1.
2. Contract PR: this document, §5.1 of `docs/llm-contract.md` (rule 4 wording), `schemas/transcript.py`,
   `schemas/job.py`, the shared `config.py` lines. Approved by Murilo, Tomás and David.
3. T4.8, PR 1: `speakers.py`, `diarization.py`, `pyannote_diarizer.py`, `load_diarizer`, the pipeline step, the fake
   diarizer and their tests. No database change.
4. T4.8, PR 2: migration, `TranscriptSpeaker`, `transcription_results.py`, `submit_transcription` hint, rule 4 in
   `sentences.py`, and `speaker=word.speaker` in `_word` of `transcripts.py` (Tomás reviews that line).
5. T4.9c: `speakers` and `diarization_status` in `GET`, the rename endpoint, tests.
6. On the VM: real model run (`test_speech_diarization_real.py`), T4.27 accuracy, T4.28 timings.

## 21. Open points

- Names in prompts: the clip snapshot would need the names next to the labels, a change to the snapshot format and the
  prompts (new prompt versions, VM tests). Not in v1.
- Correcting the speaker of a word or a stretch (section 12.3).
- Overlapping speech: v1 gives each word one speaker; `diarization.json` keeps the overlapping turns for a later
  interface.
- Re-running diarization on an existing transcript: not possible in v1 (a transcript is made once).

## 22. What T4.9 delivered (8 Dec)

T4.9a (reading), T4.9b (word corrections) and T4.9c (speakers) are done and their tests pass:

- `GET /projects/{id}/transcript` returns the segments, each word with `position` (0-based over the whole transcript,
  the number clips store) and `speaker` (the label, `null` without diarization), `sentences` built by `build_sentences`
  over the whole transcript, so their `index` matches the clips, and `diarization_status`, `speaker_count` and the
  whole `speakers` list (section 12.1). `start`/`end` filter segments and sentences by the same rule without
  renumbering them; `speakers` is never filtered.
- `PATCH /projects/{id}/transcript/words/{position}` with `{"text": "..."}` changes only a word's text, never its
  position, times or `speaker`, and records `transcript.word_corrected` with the old and the new text.
- `PATCH /projects/{id}/transcript/speakers/{label}` with `{"name": "..."}` changes only the speaker's name and records
  `transcript.speaker_renamed` (section 11); a name already used by another speaker is refused with `409`
  (section 12.2).
- The API formats live in `backend/app/schemas/transcript_api.py`; `TranscriptDocument` and the clip snapshot did not
  change in T4.9.

## Approval

| Who | Role | Approved |
| --- | --- | --- |
| Murilo | T4.8 | ☐ |
| Tomás | T4.9 | ☐ |
| David | `docs/llm-contract.md` (sections 8, 9, 15.3) | ☐ |
