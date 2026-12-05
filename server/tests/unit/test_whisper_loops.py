"""Whisper's repetition loops are not speech (engines/whisper_stt.py)."""

import pytest

from doll_server.engines.whisper_stt import remove_loops


@pytest.mark.parametrize(
    "text",
    [
        "Okay. Okay. Okay. Okay. Okay. Okay. Okay. Okay. Okay. Okay.",
        "Okay. Okay. Great. Great. Great. Great. Great. Great. Great. Great. Great.",
        "Javi, 15 5 3 5 5 5 5 5 5 5 5 5 5 5 5",
        "ha ha ha ha ha",
    ],
)
def test_a_loop_that_is_most_of_the_text_is_not_heard(text):
    assert remove_loops(text) == ""


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("Eight.", "Eight."),
        ("Bye bye!", "Bye bye!"),
        ("no no no", "no no no"),
        ("one two three four five", "one two three four five"),
        ("A polar bear.", "A polar bear."),
        ("Goodnight. Goodnight.", "Goodnight."),
        ("I'm going to take a look at the back. I'm going to take a look at the back.", "I'm going to take a look at the back."),
        ("", ""),
    ],
)
def test_real_answers_are_kept(text, kept):
    assert remove_loops(text) == kept


def test_a_short_loop_inside_a_real_sentence_keeps_the_sentence():
    text = "I think the answer is seven because I counted all the legs, yes yes yes yes"
    assert remove_loops(text) == text
