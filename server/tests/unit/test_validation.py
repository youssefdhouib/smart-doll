import json
from pathlib import Path

import pytest

from doll_server.tutor.validation import clean_question, validate_question

SEED = json.loads((Path(__file__).resolve().parents[2] / "data" / "questions_seed.json").read_text(encoding="utf-8"))["questions"]

GOOD = {
    "subject": "science",
    "level": 2,
    "kind": "word",
    "text": "What do cows drink?",
    "answers": ["water"],
    "hint": "It is clear and wet.",
    "explanation": "Cows drink water.",
}


def problems(**changes):
    return validate_question(clean_question({**GOOD, **changes}))


def test_a_good_question_has_no_problems():
    assert problems() == []


@pytest.mark.parametrize("q", SEED, ids=lambda q: q["text"])
def test_every_question_of_the_starter_bank_passes_the_gate(q):
    """The gate and the starter bank follow the same rules."""
    assert validate_question(clean_question(q)) == []


def test_what_a_person_typed_is_tidied_before_checking():
    q = clean_question({**GOOD, "subject": " Science ", "answers": [" Water ", "WATER", "", "Milk"], "text": "  What do cows drink? "})
    assert q["subject"] == "science" and q["answers"] == ["water", "milk"] and q["text"] == "What do cows drink?"


@pytest.mark.parametrize(
    ("changes", "fragment"),
    [
        ({"subject": "history"}, "subject must be one of"),
        ({"level": 0}, "level must be"),
        ({"level": 6}, "level must be"),
        ({"level": "3"}, "level must be"),
        ({"level": True}, "level must be"),
        ({"kind": "essay"}, "kind must be"),
        ({"text": ""}, "text is required"),
        ({"hint": ""}, "hint is required"),
        ({"explanation": ""}, "explanation is required"),
        ({"text": "x" * 201}, "text is too long"),
        ({"answers": []}, "at least one accepted answer"),
        ({"answers": [f"a{i}" for i in range(13)]}, "too many accepted answers"),
        ({"hint": "You can drink damn water."}, "hint contains a word that is not suitable"),
        ({"text": "What do kids kill?"}, "text contains a word that is not suitable"),
    ],
)
def test_each_kind_of_mistake_is_explained(changes, fragment):
    assert any(fragment in p for p in problems(**changes))


def test_a_hint_that_gives_the_answer_away_is_refused():
    assert any("gives the answer away" in p for p in problems(hint="Cows drink water from the trough."))


def test_an_explanation_without_the_answer_is_refused():
    assert any("explanation must contain the answer" in p for p in problems(explanation="Cows are thirsty."))


def test_a_question_that_a_child_could_pass_by_repeating_it_is_refused():
    assert any("only repeats the question" in p for p in problems(text="Say the word water.", explanation="The word is water."))


def test_a_number_question_needs_digits():
    assert any("digits" in p for p in problems(kind="number", subject="math", text="What is two plus two?",
                                               answers=["four"], explanation="Two plus two is four."))  # fmt: skip
    assert problems(kind="number", subject="math", text="What is two plus two?", answers=["4"],
                    hint="Count on your fingers.", explanation="Two plus two is four.") == []  # fmt: skip


def test_a_duplicate_is_refused_whatever_the_case():
    q = clean_question(GOOD)
    assert any("already in the bank" in p for p in validate_question(q, existing_texts=["what do COWS drink?"]))
