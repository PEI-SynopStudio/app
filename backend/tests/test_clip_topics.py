import json
import re
from pathlib import Path

import pytest

from app.core.config import PROGRESS_MAX, PROMPT_TOPIC_SEGMENTATION
from app.schemas.clips import Sentence
from app.schemas.transcript import TranscriptDocument
from app.services.clips.sentences import build_sentences, format_sentences
from app.services.clips.topics import segment_topics
from app.services.llm.client import LLMClient
from fake_llm_provider import FakeLLMProvider

SHORT_TRANSCRIPT = Path(__file__).parent / "data" / "clips" / "short_transcript.json"
SENTENCE_NUMBER = re.compile(r"^\[(\d+)\]", re.MULTILINE)


def sentences(count):
    return [
        Sentence(index=i, first_word=3 * i, last_word=3 * i + 2, start=5.0 * i, end=5.0 * i + 4, text=f"Sentence {i}.")
        for i in range(count)
    ]


def reply(*spans):
    topics = [
        {"first_sentence": first, "last_sentence": last, "title": title, "summary": f"About {title}."}
        for first, last, title in spans
    ]
    return json.dumps({"topics": topics})


def window(request):
    numbers = [int(number) for number in SENTENCE_NUMBER.findall(request.messages[1].content)]
    return numbers[0], numbers[-1]


def whole_window(request):
    first, last = window(request)
    return reply((first, last, "Everything"))


def segment(replies, items, report=lambda percent: None, language="pt"):
    provider = FakeLLMProvider({PROMPT_TOPIC_SEGMENTATION: replies})
    return segment_topics(LLMClient(provider), items, language, report), provider


def spans(topics):
    return [(topic.first_sentence, topic.last_sentence, topic.title) for topic in topics]


def test_topics_cover_the_transcript_with_words_and_times_from_the_sentences():
    items = build_sentences(TranscriptDocument.model_validate_json(SHORT_TRANSCRIPT.read_bytes()))

    topics, _ = segment([reply((0, 13, "Inflation"), (14, 26, "Energy"), (27, 39, "Education"))], items)

    assert spans(topics) == [(0, 13, "Inflation"), (14, 26, "Energy"), (27, 39, "Education")]
    assert [topic.position for topic in topics] == [0, 1, 2]
    assert topics[0].summary == "About Inflation."
    for topic in topics:
        first, last = items[topic.first_sentence], items[topic.last_sentence]
        assert (topic.first_word, topic.last_word, topic.start, topic.end) == (
            first.first_word,
            last.last_word,
            first.start,
            last.end,
        )


def test_the_prompt_holds_the_numbered_sentences_and_the_language():
    items = sentences(40)

    _, provider = segment([reply((0, 39, "Everything"))], items, language="xx")

    request = provider.requests[0]
    assert request.prompt_name == PROMPT_TOPIC_SEGMENTATION
    assert format_sentences(items) in request.messages[1].content
    assert "xx" in request.messages[0].content


@pytest.mark.parametrize(
    "count, windows",
    [
        (40, [(0, 39)]),
        (160, [(0, 159)]),
        (170, [(0, 149), (130, 169)]),
        (300, [(0, 149), (130, 279), (260, 299)]),
    ],
)
def test_long_transcripts_are_sent_in_overlapping_windows(count, windows):
    _, provider = segment([whole_window] * len(windows), sentences(count))

    assert [window(request) for request in provider.requests] == windows


def test_progress_is_reported_after_each_window():
    reports = []

    segment([whole_window] * 3, sentences(300), reports.append)

    assert reports == pytest.approx([PROGRESS_MAX / 3, 2 * PROGRESS_MAX / 3, PROGRESS_MAX])


def test_each_window_keeps_the_topic_starts_up_to_the_middle_of_its_overlap():
    replies = [
        reply((0, 99, "A"), (100, 149, "B")),
        reply((130, 199, "B again"), (200, 279, "C")),
        reply((260, 285, "C again"), (286, 299, "D")),
    ]

    topics, _ = segment(replies, sentences(300))

    assert spans(topics) == [(0, 99, "A"), (100, 199, "B"), (200, 285, "C"), (286, 299, "D")]


def test_unordered_and_overlapping_topics_are_repaired_in_reply_order():
    topics, _ = segment([reply((20, 39, "B"), (0, 25, "A"), (20, 30, "B again"))], sentences(40))

    assert spans(topics) == [(0, 19, "A"), (20, 39, "B")]


def test_numbers_outside_the_window_are_clamped_and_the_first_topic_starts_at_zero():
    topics, _ = segment([reply((5, 18, "A"), (19, 120, "B"), (150, 160, "C"))], sentences(40))

    assert spans(topics) == [(0, 18, "A"), (19, 39, "B")]


def test_the_shortest_topic_joins_its_shorter_neighbour_and_the_longer_title_is_kept():
    replies = [reply((0, 1, "Intro"), (2, 20, "A"), (21, 22, "Break"), (23, 39, "B"))]

    topics, _ = segment(replies, sentences(40))

    assert spans(topics) == [(0, 20, "A"), (21, 39, "B")]


def test_short_topics_in_a_row_do_not_swallow_the_topic_before_them():
    replies = [
        reply(
            (0, 3, "Introduction"),
            (4, 12, "Inflation"),
            (13, 25, "Energy"),
            (26, 31, "Education"),
            (32, 35, "Common rules"),
            (36, 39, "Closing"),
        )
    ]

    topics, _ = segment(replies, sentences(40))

    assert spans(topics) == [(0, 12, "Inflation"), (13, 25, "Energy"), (26, 39, "Education")]


def test_a_single_short_topic_is_kept():
    topics, _ = segment([reply((0, 2, "Only"))], sentences(3))

    assert spans(topics) == [(0, 2, "Only")]


def test_a_transcript_without_sentences_is_refused():
    with pytest.raises(ValueError):
        segment([], [])
