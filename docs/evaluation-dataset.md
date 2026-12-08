# SynopStudio – Evaluation dataset (T4.26)

> Reference material for the AI evaluation (T4.27): three recordings with documented permission, five minutes of each
> transcribed by hand with who speaks when, and five good clips per recording marked by a person.

The repository holds only this format, its validator (`backend/app/schemas/evaluation.py`) and a synthetic example
(`backend/tests/data/evaluation/example_annotation.json`). Videos, permission documents and the real annotations live
in the team's shared folder, never in git.

## 1. Shared folder

```
evaluation-dataset/
├── videos/        {id}.{ext}   original recordings
├── permissions/   {id}.pdf     licence page or written authorisation
└── annotations/   {id}.json    one annotation file per recording (section 2)
```

- `{id}`: the recording kind and a number, e.g. `lecture-01`, `debate-01`, `conference-01`.
- One recording of each kind: `lecture`, `debate`, `conference`; each 20 to 60 minutes long.
- Only recordings with documented permission: a Creative Commons licence (a saved copy of the page that shows it) or a
  written authorisation from the rights holder.

## 2. Annotation format

One JSON file per recording. Times are seconds from the start of the original video, with one decimal (e.g. `754.2`),
the same reference as the `TranscriptDocument`.

```json
{
  "format_version": 1,
  "recording": {
    "id": "lecture-01",
    "kind": "lecture",
    "title": "Introduction to public finance",
    "language": "pt",
    "duration_seconds": 2712.0,
    "source": "https://example.org/videos/public-finance",
    "licence": "CC BY 4.0",
    "permission_document": "permissions/lecture-01.pdf"
  },
  "speakers": [
    {"label": "S1", "role": "lecturer"},
    {"label": "S2", "role": "student"}
  ],
  "transcript_window": {"start": 600.0, "end": 900.0},
  "turns": [
    {"speaker": "S1", "start": 600.0, "end": 618.4, "text": "Hoje vamos ver como o Estado se financia."},
    {"speaker": "S2", "start": 618.9, "end": 623.1, "text": "Professor, isso inclui a dívida pública?"}
  ],
  "clips": [
    {"start": 1204.5, "end": 1251.0, "reason": "Clear explanation of the deficit, understandable alone.", "annotator": "TL"}
  ]
}
```

(Shortened: a real file has every turn of the window and exactly five clips.)

| Field | Rule |
| --- | --- |
| `format_version` | `1` |
| `recording.kind` | `lecture`, `debate` or `conference` |
| `recording.language` | Language code, e.g. `pt` |
| `recording.duration_seconds` | 1200 to 3600 |
| `recording.permission_document` | Path of the permission document inside the shared folder |
| `speakers[].label` | `S1`, `S2`, … in order of first appearance in the window; `role` is optional |
| `transcript_window` | Exactly 300 s, inside the recording |
| `turns[]` | Sorted by `start`; inside the window; `end` after `start`; `speaker` declared in `speakers`; `text` not empty. Turns of different speakers may overlap (overlapping speech) |
| `clips[]` | Exactly 5; anywhere in the recording; 5 to 180 s each; `reason` not empty; `annotator` holds the annotator's initials |

The turns cover all the speech in the window; silences, music and applause have no turn.

## 3. Transcription rules

Write exactly what is said, in the language spoken. The rules are the same for every annotator, so that the word error
rate (WER) of every recording is measured in the same way.

| Case | Rule |
| --- | --- |
| Words | Every word as spoken, including repetitions ("o o problema") |
| Hesitations (`eh`, `hum`, `ah`) | Left out |
| Cut words and false starts | Left out when the word is not finished; a finished word that is then corrected stays |
| Numbers | In digits, as usually written: `2024`, `3,5%`, `10h30` |
| Punctuation and capitals | Normal written punctuation (ignored by the WER, but helps reading) |
| Proper names | Correct spelling (check slides, programme or video description) |
| Foreign words | In their own spelling |
| Unintelligible stretch | `[inaudible]` in its place; it is left out of the WER |
| Overlapping speech | One turn per speaker, with overlapping times |
| Laughter, applause, music | Not transcribed |
| Turn times | To the nearest 0.1 s; a new turn when the speaker changes; a pause longer than 2 s may end a turn |

## 4. Good clips

A good clip is one the annotator would publish:
- it is understandable alone, without the rest of the recording;
- it starts where an idea starts and ends where it concludes, never in the middle of a sentence;
- it lasts 15 to 60 s when possible (the product default), never less than 5 s or more than 180 s;
- the five clips are different moments and do not overlap;
- `reason` says in one or two sentences why it is good (clear explanation, strong argument, memorable example, …).

Clips are marked before looking at the AI proposals, so that the evaluation is not biased by them.

## 5. Validation

```
cd backend
EVALUATION_DATASET_DIR=<shared folder>/evaluation-dataset/annotations python -m pytest tests/test_evaluation_dataset.py
```

Without `EVALUATION_DATASET_DIR` only the synthetic example is checked; the real dataset is never checked in CI.

## 6. To agree with T4.27

- This format, the speaker labels (`S1`, `S2`, …) and how the evaluation matches them to the diarization (T4.8).
- The text normalisation before the WER: lower case, punctuation removed, `[inaudible]` left out, numbers in digits.
