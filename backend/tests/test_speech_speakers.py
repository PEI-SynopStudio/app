import random

from app.schemas.transcript import SpeakerTurn, TranscriptDocument, TranscriptSegment, TranscriptWord
from app.services.speech.speakers import assign_speakers, normalize_labels


def document(*words):
    items = [
        TranscriptWord(text=f"w{index}", start=start, end=end, confidence=0.9, aligned=aligned)
        for index, (start, end, aligned) in enumerate((*word, True)[:3] for word in words)
    ]
    segment = TranscriptSegment(
        text="texto", start=items[0].start, end=items[-1].end, confidence=0.9, avg_logprob=-0.2,
        no_speech_prob=0.01, compression_ratio=1.1, temperature=0.0, words=items,
    )
    return TranscriptDocument(language="pt", segments=[segment])


def turn(speaker, start, end):
    return SpeakerTurn(speaker=speaker, start=start, end=end)


def speakers(*words, turns):
    return [word.speaker for word in assign_speakers(document(*words), turns).segments[0].words]


def test_a_word_takes_the_speaker_with_the_largest_overlap():
    assert speakers((1.0, 2.0), turns=[turn("SPEAKER_01", 0.0, 1.3), turn("SPEAKER_02", 1.3, 3.0)]) == ["SPEAKER_02"]


def test_the_overlap_of_every_turn_of_a_speaker_is_added_up():
    turns = [turn("SPEAKER_01", 0.0, 1.0), turn("SPEAKER_02", 1.0, 1.8), turn("SPEAKER_01", 2.0, 3.0)]

    assert speakers((0.0, 3.0), turns=turns) == ["SPEAKER_01"]


def test_a_tie_goes_to_the_turn_that_starts_first():
    assert speakers((1.0, 2.0), turns=[turn("SPEAKER_02", 1.5, 3.0), turn("SPEAKER_01", 0.0, 1.5)]) == ["SPEAKER_01"]


def test_a_word_without_overlap_takes_a_turn_at_most_half_a_second_away():
    turns = [turn("SPEAKER_01", 4.0, 4.8)]

    assert speakers((5.0, 5.3), (7.0, 7.3), turns=turns) == ["SPEAKER_01", None]


def test_point_words_take_the_turn_they_fall_in_or_the_nearest_one():
    turns = [turn("SPEAKER_01", 0.0, 1.0), turn("SPEAKER_02", 1.2, 3.0)]

    assert speakers((1.1, 1.1), (2.0, 2.0), turns=turns) == ["SPEAKER_01", "SPEAKER_02"]


def test_unaligned_words_follow_the_same_rule():
    assert speakers((1.0, 2.0, False), turns=[turn("SPEAKER_01", 0.5, 2.5)]) == ["SPEAKER_01"]


def test_a_long_turn_stays_in_sight_while_shorter_turns_inside_it_end():
    turns = [turn("SPEAKER_01", 0.0, 100.0), turn("SPEAKER_02", 10.0, 11.0)]

    assert speakers((10.2, 10.6), (50.0, 51.0), turns=turns) == ["SPEAKER_01", "SPEAKER_01"]


def test_without_turns_no_word_has_a_speaker():
    assert speakers((1.0, 2.0), turns=[]) == [None]


def test_only_the_speaker_changes_and_the_original_document_is_kept():
    original = document((1.0, 2.0), (2.1, 2.5))

    labelled = assign_speakers(original, [turn("SPEAKER_01", 0.0, 3.0)])

    assert [word.speaker for word in original.segments[0].words] == [None, None]
    assert labelled.model_dump(exclude={"segments": {0: {"words": {"__all__": {"speaker"}}}}}) == original.model_dump(
        exclude={"segments": {0: {"words": {"__all__": {"speaker"}}}}}
    )


def test_labels_are_numbered_by_first_appearance():
    turns = [turn("SPEAKER_07", 5.0, 6.0), turn("SPEAKER_02", 1.0, 4.0), turn("SPEAKER_07", 0.5, 0.9)]

    assert [(item.speaker, item.start) for item in normalize_labels(turns)] == [
        ("SPEAKER_01", 0.5), ("SPEAKER_02", 1.0), ("SPEAKER_01", 5.0),
    ]


def test_the_same_turns_always_give_the_same_labels():
    turns = [turn(f"raw_{index % 3}", float(index), index + 0.5) for index in range(12)]
    shuffled = random.Random(7).sample(turns, len(turns))

    assert normalize_labels(shuffled) == normalize_labels(turns)
