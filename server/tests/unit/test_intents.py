import pytest

from doll_server.tutor.intents import OTHER_SUBJECT, detect_intent, detect_mode, detect_move_on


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


# ---- from the voice test of 2026-12-04 ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "intent"),
    [
        ("That's hard. Can you help me?", "hint"),
        ("it's too hard", "hint"),
        ("I'm stuck", "hint"),
        ("Can you repeat?", "repeat"),
        ("Repeat the question you said earlier.", "repeat"),
        ("what was the question", "repeat"),
        # a goodbye at the end of a long sentence
        ("Nothing, I'm going to bed. Goodbye. See you later.", "stop"),
        ("I had a really nice time with you today. Bye bye!", "stop"),
    ],
)
def test_more_ways_to_ask_for_help_repeat_and_goodbye(said, intent):
    assert detect_intent(said) == intent


@pytest.mark.parametrize(
    "said",
    [
        "Say goodbye to my dog because he is very nice today",  # one sentence: not a goodbye
        "My dog likes to go to sleep in the big soft bed at night. It is warm.",
        "We said goodbye to grandma at the airport. She was going home on a plane.",
    ],
)
def test_long_sentences_about_goodbyes_are_not_a_goodbye(said):
    assert detect_intent(said) is None


@pytest.mark.parametrize(
    ("said", "subject"),
    [
        ("Let's move on. Choose another topic.", OTHER_SUBJECT),
        ("Let's move on. Please, please choose another topic. For example, science.", "science"),
        ("can we do science", "science"),
        ("No, let's do math", "math"),
        ("science please", "science"),
        ("how about some reading questions", "reading"),
        ("let's move on", None),
        ("next question", None),
        ("something else please", None),
        ("let's try another one", None),
    ],
)
def test_moving_on_and_choosing_a_subject(said, subject):
    assert detect_move_on(said) == (True, subject)


@pytest.mark.parametrize(
    "said",
    ["It's 5", "the answer is ten", "I like reading books", "I don't want to do science", "the sun", "honey", ""],
)
def test_answers_and_opinions_are_not_moving_on(said):
    assert detect_move_on(said) == (False, None)


@pytest.mark.parametrize(
    "said",
    ["Okay, let's get back to question game.", "let's continue the game", "I want more questions",
     "can we go back to the quiz", "let's do the question game", "Yes, I want to play a question game."],
)
def test_going_back_to_the_game(said):
    assert detect_mode(said) == "play"


@pytest.mark.parametrize("said", ["I want to go back to my room", "no more questions", "I don't want to go back to the game"])
def test_not_going_back_to_the_game(said):
    assert detect_mode(said) != "play"
