"""Talk first, then the lesson (tutor/companion.py)."""

import random
from collections.abc import Iterator

import pytest

from doll_server.core.conversation import Conversation
from doll_server.core.responders import NOT_HEARD
from doll_server.storage.db import Database
from doll_server.tutor.companion import (
    BACK_TO_TALK,
    KEEP_TALKING,
    MODEL_DOWN,
    OFFER,
    START_GAME,
    TALK_PROMPT,
    TIME_UP,
    WELCOME,
    CompanionResponder,
)
from doll_server.tutor.intents import detect_mode
from doll_server.tutor.session import GOODBYE, LIMIT_REACHED, TutorResponder

from .fakes import Q1, Q2, Q3, FakeSTT, FakeTTS, ScriptedBank


class TalkLLM:
    """Answers every chat turn with the same words, and remembers what it was asked."""

    def __init__(self, reply="That sounds fun!"):
        self.reply, self.prompts = reply, []

    def stream(self, system_prompt, user_text) -> Iterator[str]:
        self.prompts.append((system_prompt, user_text))
        if isinstance(self.reply, Exception):
            raise self.reply
        yield from [self.reply[:4], self.reply[4:]]


@pytest.fixture
def db():
    database = Database()
    yield database
    database.close()


def doll(db, llm=None, offer_after=3):
    tutor = TutorResponder(db, ScriptedBank(db, [Q1, Q2, Q3]), None, rng=random.Random(0))
    return CompanionResponder(tutor, llm or TalkLLM(), offer_after=offer_after)


def say(d, text) -> str:
    return "".join(d.reply(text))


def opening(d) -> str:
    return "".join(d.opening())


# ---- the words that switch modes ----------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "Let's play!", "let's play a game", "Can we play the question game?", "play", "the game", "quiz me",
    "Ask me a question.", "ask me some questions please", "I want to play a game", "questions", "game please",
    "Let’s play", "can you quiz me", "the quiz", "let's learn",
])
def test_play_words(text):
    assert detect_mode(text) == "play"


@pytest.mark.parametrize("text", [
    "let's talk", "Can we just talk?", "talk", "I want to chat", "let's talk instead", "talking please",
    "no more questions",
])
def test_talk_words(text):
    assert detect_mode(text) == "talk"


@pytest.mark.parametrize("text", [
    "I want to play football", "my sister talks a lot", "I played a game with my dad",
    "what game do you like", "we talked about dogs", "I like questions about space", "", "um",
])
def test_ordinary_sentences_do_not_switch(text):
    assert detect_mode(text) not in ("play", "talk")


@pytest.mark.parametrize("text,mode", [("yes", "yes"), ("Yeah!", "yes"), ("okay let's go", "yes"), ("sure", "yes"),
                                       ("no", "no"), ("No thank you.", "no"), ("not now", "no"), ("yes I have a dog", None)])
def test_yes_and_no(text, mode):
    assert detect_mode(text) == mode


# ---- talking ----------------------------------------------------------------------------------------


def test_the_doll_asks_talk_or_play_first(db):
    d = doll(db)
    assert opening(d) == WELCOME
    assert d.mode == "talk"


def test_talking_uses_the_model_with_the_child_prompt(db):
    llm = TalkLLM("I love dogs too!")
    d = doll(db, llm)
    opening(d)
    assert say(d, "I have a dog called Max") == "I love dogs too!"
    assert llm.prompts == [(TALK_PROMPT, "I have a dog called Max")]


def test_the_talk_prompt_keeps_the_doll_short_and_safe():
    for rule in ("6 to 9", "short", "address", "secrets", "record", "grown-up", "emojis"):
        assert rule in TALK_PROMPT


def test_the_game_is_offered_after_three_talking_turns(db):
    d = doll(db)
    opening(d)
    assert OFFER not in say(d, "I like cats")
    assert OFFER not in say(d, "and pizza")
    third = say(d, "and the moon")
    assert third.endswith(OFFER)
    assert d.expected_answers() == ("yes", "no")


def test_yes_after_the_offer_starts_the_game(db):
    d = doll(db, offer_after=1)
    opening(d)
    say(d, "I like cats")
    assert say(d, "yes") == f"{START_GAME} {Q1.text}"
    assert d.mode == "game"
    assert d.expected_answers() == Q1.answers


def test_no_after_the_offer_keeps_talking_and_waits_before_offering_again(db):
    d = doll(db, offer_after=2)
    opening(d)
    say(d, "a")
    say(d, "b")
    assert say(d, "no thanks") == KEEP_TALKING
    assert d.mode == "talk"
    assert OFFER not in say(d, "c")


def test_a_plain_yes_without_an_offer_is_just_talk(db):
    llm = TalkLLM("Great!")
    d = doll(db, llm)
    opening(d)
    assert say(d, "yes") == "Great!"
    assert d.mode == "talk"


def test_lets_play_starts_the_game_at_any_time(db):
    d = doll(db)
    opening(d)
    assert say(d, "let's play") == f"{START_GAME} {Q1.text}"


def test_the_game_is_the_normal_lesson_and_is_scored(db):
    d = doll(db)
    opening(d)
    say(d, "quiz me")
    answer = say(d, "two")
    assert answer.endswith(Q2.text)
    assert db.rating(d._tutor._child, "math")[1] == 1  # one attempt saved


def test_lets_talk_during_the_game_goes_back_without_scoring(db):
    llm = TalkLLM("Cool!")
    d = doll(db, llm)
    opening(d)
    say(d, "let's play")
    assert say(d, "let's talk") == BACK_TO_TALK
    assert d.mode == "talk"
    assert d._tutor.current_question is None
    assert db.rating(d._tutor._child, "math")[1] == 0
    assert say(d, "I saw a rainbow") == "Cool!"


def test_stop_during_the_game_says_goodbye_and_the_next_words_are_talk(db):
    d = doll(db, TalkLLM("Hello again!"))
    opening(d)
    say(d, "let's play")
    assert say(d, "stop") == GOODBYE
    assert d.mode == "talk"
    assert say(d, "hi") == "Hello again!"


def test_stop_while_talking_says_goodbye_without_the_model(db):
    llm = TalkLLM()
    d = doll(db, llm)
    opening(d)
    assert say(d, "bye") == GOODBYE
    assert llm.prompts == []


def test_not_heard_depends_on_the_mode(db):
    d = doll(db)
    opening(d)
    assert d.not_heard() == NOT_HEARD
    say(d, "let's play")
    assert Q1.text in d.not_heard()


def test_reset_goes_back_to_talking(db):
    d = doll(db)
    opening(d)
    say(d, "let's play")
    d.reset()
    assert d.mode == "talk"
    assert d._tutor.current_question is None
    assert opening(d) == WELCOME


@pytest.mark.parametrize("prying", ["Where do you live?", "What is your name?", "What's your address?",
                                    "What school do you go to?", "How old are you?", "Where are you from?",
                                    "Are you home alone?", "Let us keep it a secret."])
def test_the_doll_never_asks_for_private_details_even_if_the_model_does(db, prying):
    d = doll(db, TalkLLM(f"I am a toy doll. {prying}"))
    opening(d)
    assert say(d, "what is your address").strip() == "I am a toy doll."


def test_a_reply_that_was_all_prying_is_replaced(db):
    d = doll(db, TalkLLM("Where do you live?"))
    opening(d)
    assert say(d, "hello") == KEEP_TALKING


def test_harmless_questions_back_are_kept(db):
    d = doll(db, TalkLLM("I like cats too. What is your favourite animal?"))
    opening(d)
    assert say(d, "I like cats") == "I like cats too. What is your favourite animal?"


def test_a_broken_model_does_not_leave_the_doll_silent(db):
    d = doll(db, TalkLLM(ConnectionError("ollama down")))
    opening(d)
    assert say(d, "hello") == MODEL_DOWN


# ---- safety and the parent's limits --------------------------------------------------------------


def test_worrying_words_get_fixed_words_and_an_alert_not_the_model(db):
    llm = TalkLLM()
    d = doll(db, llm)
    opening(d)
    reply = say(d, "a stranger gave me candy")
    assert reply and llm.prompts == []
    assert db.alerts(d._tutor._child)


def test_private_details_are_not_sent_to_the_model(db):
    llm = TalkLLM()
    d = doll(db, llm)
    opening(d)
    say(d, "my address is 12 rose street")
    assert llm.prompts == []


def test_what_the_child_says_while_talking_is_not_saved(db):
    d = doll(db)
    opening(d)
    say(d, "my favourite secret word is banana")
    dump = "\n".join(db._conn.iterdump())
    assert "banana" not in dump


def test_talking_time_counts_as_a_session(db):
    d = doll(db)
    opening(d)
    say(d, "hello")
    assert db.sessions_per_day(d._tutor._child, 1)[-1] is not None
    assert db._conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1


def test_no_talking_once_the_daily_limit_is_used_up(db):
    d = doll(db)
    db.set_settings(d._tutor._child, {"daily_limit_minutes": 0})
    assert opening(d) == LIMIT_REACHED
    assert say(d, "hello") == TIME_UP
    assert say(d, "let's play") == TIME_UP
    assert d.mode == "talk"


# ---- with the whole conversation (speech in, sentences out) -------------------------------------


def test_through_the_conversation_every_sentence_is_filtered(db):
    llm = TalkLLM("You are stupid. Let us be friends.")
    d = doll(db, llm)
    spoken = []
    conv = Conversation(FakeSTT("I am bored"), llm, FakeTTS(), responder=d,
                        sentence_filter=lambda s: spoken.append(s) or s.replace("stupid", "silly"))
    turn = conv.respond(b"\0\0" * 1600, 16000)
    assert "stupid" not in turn.reply_text
    assert len(spoken) >= 2
