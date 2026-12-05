"""Checked answers to classic "why" questions (tutor/facts.py)."""

import pytest

from doll_server.tutor.facts import known_answer


@pytest.mark.parametrize(
    ("question", "words"),
    [
        ("Why is the sky blue?", "blue light"),
        ("why is the sky orange at sunset", "red and orange"),
        ("What makes a rainbow?", "raindrops"),
        ("why are leaves green", "chlorophyll"),
        ("why is it dark at night", "spins"),
        ("How many planets are there?", "eight"),
        ("What happened to the dinosaurs?", "rock from space"),
        ("Why do we need to sleep?", "grow"),
        ("why is the sea salty", "salt"),
        ("How do bees make honey?", "nectar"),
    ],
)
def test_classic_questions_get_their_checked_answer(question, words):
    assert words in known_answer(question)


@pytest.mark.parametrize(
    "said",
    ["I have a sky blue shirt", "why do I have to go to bed at night", "how many colors are in a rainbow",
     "why can we not sleep over at grandma's", "why do giraffes have long necks", "I like dinosaurs", ""],
)
def test_other_sentences_are_left_to_the_model(said):
    assert known_answer(said) is None


def test_every_answer_is_short_and_speakable():
    from doll_server.tutor.facts import _FACTS
    for _, answer in _FACTS:
        assert len(answer.split()) <= 30 and not any(c in answer for c in "*#[]{}<>")
