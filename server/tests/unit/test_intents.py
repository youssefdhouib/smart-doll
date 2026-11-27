import pytest

from doll_server.tutor.intents import detect_intent


@pytest.mark.parametrize(
    ("said", "intent"),
    [
        ("stop", "stop"),
        ("I want to stop now", "stop"),
        ("goodbye", "stop"),
        ("bye bye", "stop"),
        ("repeat", "repeat"),
        ("can you repeat that", "repeat"),
        ("say it again", "repeat"),
        ("again", "repeat"),
        ("pardon", "repeat"),
        ("hint", "hint"),
        ("can I have a clue", "hint"),
        ("help me", "hint"),
        ("I don't know", "unknown"),
        ("I do not know", "unknown"),
        ("no idea", "unknown"),
        ("dunno", "unknown"),
        ("skip", "skip"),
        ("next question please", "skip"),
        ("pass", "skip"),
    ],
)
def test_commands_are_understood(said, intent):
    assert detect_intent(said) == intent


@pytest.mark.parametrize(
    "said",
    [
        "five",
        "the answer is blue",
        "",
        "   ",
        "it is a polar bear",
        # a long sentence is an answer even if it contains a command word
        "the sign at the corner of the street tells cars to stop and wait there",
    ],
)
def test_answers_are_not_mistaken_for_commands(said):
    assert detect_intent(said) is None
