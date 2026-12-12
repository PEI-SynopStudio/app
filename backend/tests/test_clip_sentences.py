from pathlib import Path

from app.schemas.clips import Sentence
from app.schemas.transcript import TranscriptDocument, TranscriptSegment, TranscriptWord
from app.services.clips.sentences import attaches_to_previous, build_sentences, format_sentences, join_words

SHORT_TRANSCRIPT = Path(__file__).parent / "data" / "clips" / "short_transcript.json"


def short_document():
    return TranscriptDocument.model_validate_json(SHORT_TRANSCRIPT.read_bytes())


def document(*segments):
    return TranscriptDocument(language="pt", segments=[segment(words) for words in segments])


def segment(words):
    items = [
        TranscriptWord(text=text, start=start, end=end, confidence=0.9, aligned=True, speaker=next(iter(speaker), None))
        for text, start, end, *speaker in words
    ]
    return TranscriptSegment(
        text=" ".join(item.text for item in items),
        start=items[0].start,
        end=items[-1].end,
        confidence=0.9,
        avg_logprob=-0.2,
        no_speech_prob=0.01,
        compression_ratio=1.2,
        temperature=0.0,
        words=items,
    )


def sentence(index, start, end, text, speaker=None):
    return Sentence(index=index, first_word=0, last_word=0, start=start, end=end, speaker=speaker, text=text)


def find(sentences, beginning):
    return next(item for item in sentences if item.text.startswith(beginning))


def test_every_word_is_in_exactly_one_sentence_in_order():
    words = [word for item in short_document().segments for word in item.words]

    sentences = build_sentences(short_document())

    assert [item.index for item in sentences] == list(range(len(sentences)))
    assert sentences[0].first_word == 0
    assert sentences[-1].last_word == len(words) - 1
    assert all(following.first_word == previous.last_word + 1 for previous, following in zip(sentences, sentences[1:]))
    assert " ".join(item.text for item in sentences) == " ".join(word.text for word in words)


def test_a_sentence_takes_its_times_from_its_words_across_segments():
    words = [word for item in short_document().segments for word in item.words]

    found = find(build_sentences(short_document()), "Portugal produz")

    assert found.text.endswith("fontes renováveis.")
    assert (found.start, found.end) == (words[found.first_word].start, words[found.last_word].end)


def test_abbreviations_do_not_end_a_sentence():
    sentences = build_sentences(short_document())

    assert find(sentences, "Como disse o Sr. Ministro").text.endswith("para o crescimento.")
    assert find(sentences, "O Dr. Rui Costa").text.endswith("um pouco diferente.")
    assert find(sentences, "A Prof. Ana Lopes").text.endswith("distrito de Aveiro.")


def test_question_and_exclamation_marks_and_ellipsis_end_a_sentence():
    sentences = build_sentences(short_document())

    assert find(sentences, "Mas será que").text == "Mas será que isso chega para baixar a fatura das famílias?"
    assert find(sentences, "Esta confusão").text.endswith("do estudo!")
    assert find(sentences, "Ninguém sabe").text.endswith("daqui a dez anos…")


def test_a_long_pause_ends_a_sentence():
    sentences = build_sentences(short_document())
    paused = find(sentences, "Vamos então fazer uma pequena pausa")

    assert paused.text.endswith("do diapositivo")
    assert sentences[paused.index + 1].text.startswith("Como podem ver")


def test_a_long_run_without_punctuation_is_cut_at_the_word_limit():
    sentences = build_sentences(short_document())
    run = find(sentences, "o que os professores")

    assert run.last_word - run.first_word + 1 == 60
    assert run.text.endswith("e isso")
    assert sentences[run.index + 1].text.startswith("cria uma enorme confusão")


def test_a_sentence_ends_when_it_reaches_the_time_limit():
    words = [("palavra", float(second), float(second) + 1.0) for second in range(25)]

    sentences = build_sentences(document(words))

    assert (sentences[0].last_word, sentences[0].end) == (19, 20.0)
    assert sentences[1].first_word == 20


def test_a_pause_of_exactly_the_limit_ends_a_sentence():
    sentences = build_sentences(document([("Bom", 0.0, 1.3), ("dia", 3.3, 3.6)]))

    assert [item.text for item in sentences] == ["Bom", "dia"]


def test_speaker_is_unknown_without_diarization():
    assert all(item.speaker is None for item in build_sentences(short_document()))


def test_the_same_transcript_always_gives_the_same_sentences():
    assert build_sentences(short_document()) == build_sentences(short_document())


def test_a_transcript_without_words_has_no_sentences():
    assert build_sentences(TranscriptDocument(language="pt", segments=[])) == []


def test_format_sentences_writes_one_line_per_sentence():
    text = format_sentences([
        sentence(42, 723.48, 727.6, "A inflação desceu."),
        sentence(43, 727.7, 730.5, "Por três fatores."),
    ])

    assert text == "[42] (12:03, 4s) A inflação desceu.\n[43] (12:07, 3s) Por três fatores."


def test_format_uses_hours_from_one_hour():
    text = format_sentences([sentence(0, 3599.9, 3601.0, "Antes."), sentence(1, 3725.9, 3730.0, "Depois.")])

    assert text == "[0] (59:59, 1s) Antes.\n[1] (1:02:05, 4s) Depois."


def test_duration_is_rounded_half_up_and_at_least_one_second():
    text = format_sentences([sentence(0, 0.0, 2.5, "Meio."), sentence(1, 3.0, 3.2, "Curta.")])

    assert text == "[0] (00:00, 3s) Meio.\n[1] (00:03, 1s) Curta."


def test_speaker_is_shown_when_known():
    text = format_sentences([sentence(42, 723.48, 727.6, "Inflation was lower.", speaker="Speaker 1")])

    assert text == "[42] (12:03, 4s) Speaker 1: Inflation was lower."



def test_hyphenated_words_stay_whole_in_the_sentence_text():
    sentences = build_sentences(document([
        ("Isto", 0.0, 0.3),
        ("motiva", 0.3, 0.7),
        ("-nos", 0.7, 0.9),
        ("no", 0.9, 1.0),
        ("dia", 1.0, 1.2),
        ("-a", 1.2, 1.3),
        ("-dia.", 1.3, 1.6),
    ]))

    assert [(item.text, item.first_word, item.last_word) for item in sentences] == [
        ("Isto motiva-nos no dia-a-dia.", 0, 6)
    ]


def test_a_dash_between_words_and_a_negative_number_keep_their_space():
    assert join_words(["Lisboa", "-", "Porto", "com", "-5", "graus."]) == "Lisboa - Porto com -5 graus."


def test_every_hyphenated_part_of_a_word_is_attached():
    assert join_words(["Fá", "-lo", "-ão", "amanhã."]) == "Fá-lo-ão amanhã."


def test_a_change_of_speaker_ends_a_sentence():
    sentences = build_sentences(document([
        ("Sim", 0.0, 0.3, "SPEAKER_01"), ("concordo", 0.4, 0.8, "SPEAKER_01"),
        ("mas", 0.9, 1.1, "SPEAKER_02"), ("porquê", 1.2, 1.5, "SPEAKER_02"),
    ]))

    assert [(item.text, item.speaker) for item in sentences] == [("Sim concordo", "SPEAKER_01"), ("mas porquê", "SPEAKER_02")]


def test_a_word_without_speaker_never_ends_a_sentence():
    sentences = build_sentences(document([
        ("Sim", 0.0, 0.3, "SPEAKER_01"), ("hum", 0.4, 0.6), ("concordo", 0.7, 1.0, "SPEAKER_02"),
    ]))

    assert [(item.text, item.speaker) for item in sentences] == [("Sim hum concordo", "SPEAKER_01")]


def test_a_sentence_takes_the_speaker_of_its_first_labelled_word():
    sentences = build_sentences(document([("hum", 0.0, 0.2), ("Bom", 0.3, 0.5, "SPEAKER_02"), ("dia.", 0.6, 0.9, "SPEAKER_02")]))

    assert [(item.text, item.speaker) for item in sentences] == [("hum Bom dia.", "SPEAKER_02")]


def test_only_a_hyphenated_part_attaches_to_the_previous_word():
    words = ("-nos", "-dia", "-", "-5", "nos")

    assert [attaches_to_previous(word) for word in words] == [True, True, False, False, False]
