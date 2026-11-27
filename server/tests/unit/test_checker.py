import json
from pathlib import Path

import pytest

from doll_server.tutor.checker import check_answer
from doll_server.tutor.numbers import extract_numbers

LABELLED = Path(__file__).resolve().parents[1] / "data" / "labelled_answers.json"
KINDS = {"n": "number", "w": "word"}


# ---- numbers ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("5", [5]),
        ("five", [5]),
        ("twenty one", [21]),
        ("twenty-one", [21]),
        ("twenty", [20]),
        ("two hundred", [200]),
        ("a hundred", [100]),
        ("two plus three is five", [2, 3, 5]),
        ("I have 12 apples", [12]),
        ("no numbers here", []),
        ("", []),
        ("Fifteen!", [15]),
    ],
)
def test_extract_numbers(text, expected):
    assert extract_numbers(text) == expected


def test_sound_alike_words_are_only_numbers_when_asked_for():
    assert extract_numbers("to for free") == []
    assert extract_numbers("to for free", sounds_like=True) == [2, 4, 3]


# ---- the checker, one behaviour at a time ---------------------------------------------------


def right(said, kind, *accepted):
    return check_answer(said, kind, accepted).correct


def test_sound_alike_words_count_as_numbers_only_in_a_very_short_answer():
    """Found by a worrying-sentence test: 'I want to hurt myself' was judged a right answer to 'one plus one'."""
    assert right("to", "number", "2") and right("it is for", "number", "4")
    assert not right("I want to hurt myself", "number", "2")
    assert not right("I ate all my lunch today", "number", "8")
    assert not right("what is it for", "number", "4")
    assert right("I want two", "number", "2")  # a real number word still counts in a longer sentence


def test_the_last_number_said_is_the_answer():
    assert right("three no five", "number", "5")
    assert not right("five no three", "number", "5")


def test_a_longer_word_with_a_small_recognition_error_is_still_accepted():
    assert right("elephent", "word", "elephant")  # one wrong letter in a long word
    assert right("elephants", "word", "elephant")


def test_known_limit_a_big_misspelling_is_not_accepted():
    # "elefant" is 80 % similar to "elephant", exactly like "money" to "honey": no threshold can
    # accept one and refuse the other, and accepting a wrong answer is the worse mistake.
    assert not right("elefant", "word", "elephant")


def test_short_words_must_match_exactly():
    assert not right("hat", "word", "cat")
    assert not right("bed", "word", "bee")
    assert not right("money", "word", "honey")  # 80 % similar is not enough


def test_a_negated_answer_is_wrong():
    assert not right("it is not blue", "word", "blue")
    assert not right("it's not a circle", "word", "circle")
    assert right("it is blue", "word", "blue")


def test_the_verdict_says_which_answer_was_recognised():
    v = check_answer("I think it is round", "word", ("circle", "round"))
    assert v.correct and v.heard == "round"


def test_empty_and_junk_answers_are_wrong():
    for said in ["", "   ", "um", "...", "I don't know"]:
        assert not right(said, "word", "blue")
        assert not right(said, "number", "5")


# ---- accuracy on the hand-labelled set ---------------------------------------------------------


def load_rows():
    return json.loads(LABELLED.read_text(encoding="utf-8"))["rows"]


def test_the_labelled_set_is_big_enough_and_balanced():
    rows = load_rows()
    assert len(rows) >= 100
    positives = sum(label for *_, label in rows)
    assert 0.3 < positives / len(rows) < 0.6  # not a set that a "always wrong" checker could pass


def test_accuracy_on_the_labelled_child_answers():
    rows = load_rows()
    mistakes = []
    for kind, accepted, said, label in rows:
        got = check_answer(said, KINDS[kind], tuple(accepted.split("|"))).correct
        if got != bool(label):
            mistakes.append((accepted, said, label))
    accuracy = 1 - len(mistakes) / len(rows)
    assert accuracy >= 0.97, f"accuracy {accuracy:.1%}, mistakes: {mistakes}"
