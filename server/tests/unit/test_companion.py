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
    NAMED_WELCOMES,
    NOTHING_SAID,
    OFFER,
    START_GAME,
    TALK_PROMPT,
    TIME_UP,
    TOLD_A_GROWN_UP,
    WELCOME,
    WELCOMES,
    CompanionResponder,
)
from doll_server.tutor.intents import detect_mode
from doll_server.tutor.session import (
    GOODBYE,
    LIMIT_REACHED,
    TAKE_YOUR_TIME,
    WHEN_READY,
    TutorResponder,
)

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
    return "".join(d.reply(text)).strip()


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


@pytest.mark.parametrize(
    "words",
    ["bye", "Bye bye!", "Goodbye.", "See you!", "See ya later", "Good night", "Goodnight!", "I'm off.",
     "I'm leaving now", "I have to go now.", "I gotta go", "Talk to you later!", "Time to go to bed"],
)
def test_goodbye_words_end_the_talk_and_ask_to_sleep(db, words):
    llm = TalkLLM()
    d = doll(db, llm)
    opening(d)
    assert say(d, words) == GOODBYE
    assert d.said_goodbye
    assert llm.prompts == []


@pytest.mark.parametrize(
    "words",
    ["Do I have to go to school tomorrow?", "I want to see your house", "I'm going to do it", "maybe later",
     "I like going to the park"],
)
def test_ordinary_sentences_are_not_a_goodbye(db, words):
    d = doll(db, TalkLLM("Nice!"))
    opening(d)
    say(d, words)
    assert not d.said_goodbye


def test_goodbye_during_the_game_also_asks_to_sleep(db):
    d = in_game(db)
    assert say(d, "bye bye") == GOODBYE
    assert d.said_goodbye
    say(d, "hi")
    assert not d.said_goodbye  # only the goodbye turn


def test_not_heard_first_gives_thinking_time_in_both_modes(db):
    d = doll(db)
    opening(d)
    assert d.not_heard() == TAKE_YOUR_TIME
    assert d.not_heard() == NOT_HEARD
    say(d, "let's play")
    assert d.not_heard() == TAKE_YOUR_TIME
    assert Q1.text in d.not_heard()


def test_reset_goes_back_to_talking(db):
    d = doll(db)
    opening(d)
    say(d, "let's play")
    d.reset()
    assert d.mode == "talk"
    assert d._tutor.current_question is None
    assert opening(d) == WELCOMES[1]  # a new wake-up: still "talk or play?", in other words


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


# ---- from the first voice test (2026-12-04): asking the doll, stopping the game, thinking -------------

from doll_server.tutor.companion import ASK_AWAY, BACK_TO_GAME, NO_SPOILER
from doll_server.tutor.intents import detect_asking, detect_pause, is_question_for_doll


def in_game(db, llm=None):
    d = doll(db, llm)
    opening(d)
    say(d, "let's play")
    return d


def test_can_i_ask_a_question_pauses_the_game_and_the_answer_comes_back_to_it(db):
    llm = TalkLLM("Giraffes have long necks to reach high leaves.")
    d = in_game(db, llm)
    assert say(d, "Okay, can I ask a question?") == ASK_AWAY
    assert d.expected_answers() == ()
    reply = say(d, "why do giraffes have long necks")
    assert reply == f"Giraffes have long necks to reach high leaves. {BACK_TO_GAME} {Q1.text}"
    assert d._tutor._tries == 0 and d.mode == "game"


def test_a_question_said_right_after_can_i_ask_is_answered_at_once(db):
    d = in_game(db, TalkLLM("Cats purr when they are happy."))
    reply = say(d, "Can I ask you, why do cats purr?")
    assert reply.startswith("Cats purr when they are happy.") and reply.endswith(Q1.text)


def test_a_direct_question_during_the_game_is_answered_not_graded(db):
    llm = TalkLLM("Dogs bark to talk to us.")
    d = in_game(db, llm)
    reply = say(d, "Why do dogs bark at night?")
    assert reply.startswith("Dogs bark to talk to us.") and reply.endswith(Q1.text)
    assert d._tutor._tries == 0


def test_the_doll_never_gives_away_the_quiz_answer_when_asked(db):
    d = in_game(db, TalkLLM("One plus one is two."))
    reply = say(d, "What is one plus one equal to?")
    assert reply.startswith(NO_SPOILER) and "two" not in reply.replace(Q1.text, "")


def test_a_short_answer_said_like_a_question_is_still_an_answer(db):
    llm = TalkLLM()
    d = in_game(db, llm)
    say(d, "is it 2?")
    assert llm.prompts == []  # graded, not sent to the model
    assert d._tutor.current_question == Q2


def test_stop_the_question_game_inside_a_long_sentence_goes_back_to_talk(db):
    d = in_game(db)
    assert say(d, "I want to ask you a question. Can you stop the question game?") == BACK_TO_TALK
    assert d.mode == "talk"


def test_i_want_to_play_questions_with_you_starts_the_game(db):
    d = doll(db)
    opening(d)
    assert say(d, "I want to play questions with you.").startswith(START_GAME)


def test_thinking_out_loud_during_the_game_gets_time(db):
    d = in_game(db)
    assert say(d, "hmm let me think") == TAKE_YOUR_TIME
    assert say(d, "thank you") == WHEN_READY
    assert d._tutor._tries == 0


def test_the_offer_never_follows_the_dolls_own_question(db):
    d = doll(db, TalkLLM("Do you like cats?"), offer_after=1)
    opening(d)
    assert OFFER not in say(d, "I like animals")
    d._llm.reply = "Cats are soft."
    assert say(d, "yes I do").endswith(OFFER)


@pytest.mark.parametrize("text,asking,rest", [
    ("Okay, can I ask a question?", True, ""), ("can I ask you something", True, ""),
    ("I have a question for you", True, ""), ("can I ask why is the sky blue", True, "why is the sky blue"),
    ("can I have a cookie", False, ""), ("two", False, ""),
])
def test_detect_asking(text, asking, rest):
    assert detect_asking(text) == (asking, rest)


@pytest.mark.parametrize("text,yes", [
    ("Why is the sky blue?", True), ("What do cats eat at night", True), ("is it four?", False),
    ("four", False), ("the answer is honey", False), ("Do you like pizza?", True),
])
def test_is_question_for_doll(text, yes):
    assert is_question_for_doll(text) is yes


@pytest.mark.parametrize("text,kind", [
    ("um", "think"), ("wait a second", "think"), ("let me think", "think"), ("okay", "filler"),
    ("No, no, no", "filler"), ("thank you", "filler"), ("ah", "filler"), ("honey", None), ("I don't know", None),
    ("Him, let me think!", "think"), ("okay hold on", "think"), ("let me think it is a bee that makes honey", None),
])
def test_detect_pause(text, kind):
    assert detect_pause(text) == kind


def test_a_long_answer_to_the_childs_question_is_cut_at_a_sentence_end(db):
    long = "Giraffes eat leaves. " + "Their long necks reach the leaves at the very top of the tall trees all day. " * 3
    d = in_game(db, TalkLLM(long))
    reply = say(d, "Why do giraffes have long necks?")
    spoken = reply.replace(f"{BACK_TO_GAME} {Q1.text}", "").strip()
    assert spoken.startswith("Giraffes eat leaves.") and len(spoken.split()) <= 30


# ---- from the voice test of 2026-12-04 ---------------------------------------------------------------


def test_repeat_while_talking_says_the_last_words_again(db):
    d = doll(db, TalkLLM("Elephants are my favourite animal."))
    opening(d)
    assert say(d, "Can you repeat?") == WELCOME
    say(d, "what is your favourite animal")
    assert say(d, "Repeat what you said earlier.") == "Elephants are my favourite animal."


def test_repeat_before_the_doll_spoke_is_answered_kindly(db):
    d = doll(db)
    assert say(d, "say it again") == NOTHING_SAID


def test_thats_hard_can_you_help_me_gives_the_hint_in_the_game(db):
    llm = TalkLLM("Of course, I am here to help.")
    d = doll(db, llm)
    say(d, "let's play")
    out = say(d, "That's hard. Can you help me?")
    assert Q1.hint in out and llm.prompts == []  # the lesson's own hint, not the chat model


def test_can_you_repeat_the_question_during_the_game_repeats_it(db):
    d = doll(db)
    say(d, "let's play")
    assert say(d, "Can you repeat the question?") == Q1.text


def test_lets_move_on_during_the_game_gives_another_question(db):
    d = doll(db)
    say(d, "let's play")
    out = say(d, "Let's move on. Please choose another topic, for example science.")
    assert Q1.explanation in out and out.endswith(Q3.text) and d.mode == "game"


def test_can_we_do_science_while_talking_starts_the_game_on_science(db):
    d = doll(db)
    out = say(d, "Can we do some science questions?")
    assert out.startswith(START_GAME) and out.endswith(Q3.text) and d.mode == "game"


def test_lets_get_back_to_the_question_game_starts_it(db):
    d = doll(db)
    say(d, "let's play")
    say(d, "stop the question game")
    out = say(d, "Okay, let's get back to question game.")
    assert out.startswith(START_GAME) and d.mode == "game"


def test_a_goodbye_at_the_end_of_a_long_sentence_puts_the_doll_to_sleep(db):
    d = doll(db)
    assert say(d, "Nothing, I'm going to bed. Goodbye. See you later.") == GOODBYE
    assert d.said_goodbye


def test_classic_why_questions_get_a_checked_answer_not_the_models(db):
    llm = TalkLLM("The sky is blue because of tiny water droplets.")
    d = doll(db, llm)
    out = say(d, "Why is the sky blue?")
    assert "water droplets" not in out and "blue light" in out and llm.prompts == []


def test_a_checked_answer_is_also_used_during_the_game(db):
    llm = TalkLLM("Because of water droplets.")
    d = in_game(db, llm)
    out = say(d, "Why is the sky blue?")
    assert "blue light" in out and out.endswith(f"{BACK_TO_GAME} {Q1.text}") and llm.prompts == []


def test_each_wake_up_gets_the_next_greeting(db):
    d = doll(db)
    seen = []
    for _ in range(len(WELCOMES) + 1):
        seen.append(opening(d))
        d.reset()
    assert seen[: len(WELCOMES)] == list(WELCOMES) and seen[-1] == WELCOME
    assert all("talk" in g or "chat" in g for g in WELCOMES) and all("question game" in g for g in WELCOMES)


# ---- the child's name -------------------------------------------------------------------------


def named_doll(db, llm=None):
    tutor = TutorResponder(db, ScriptedBank(db, [Q1, Q2, Q3]), None, child_name="Doudi", rng=random.Random(0))
    return CompanionResponder(tutor, llm or TalkLLM())


def test_the_greetings_use_the_childs_name(db):
    d = named_doll(db)
    seen = []
    for _ in range(len(NAMED_WELCOMES)):
        seen.append(opening(d))
        d.reset()
    assert seen == [g.format(name="Doudi") for g in NAMED_WELCOMES]
    assert all("Doudi" in g for g in seen) and all("question game" in g for g in seen)


def test_the_talk_model_knows_the_name_but_the_default_child_has_none(db):
    llm = TalkLLM()
    d = named_doll(db, llm)
    opening(d)
    say(d, "I like cats")
    assert "The child's name is Doudi" in llm.prompts[-1][0]

    plain_llm = TalkLLM()
    plain = doll(db, plain_llm)
    opening(plain)
    say(plain, "I like cats")
    assert "name is" not in plain_llm.prompts[-1][0]
    assert opening(doll(db)) == WELCOME  # no name set: "Hi!", never "Hi child!"


def test_a_worry_in_the_game_stops_it_and_the_child_can_play_again_later(db):
    d = doll(db)
    opening(d)
    say(d, "let's play")
    out = say(d, "A man I don't know told me to get in his van")
    assert "grown-up" in out and "stop the game" in out
    assert Q1.text not in out and Q2.text not in out  # no quiz question right after a worry
    assert d.mode == "talk" and d._tutor.current_question is None
    assert [a["kind"] for a in db.alerts(d._tutor._child)] == ["stranger"]
    assert say(d, "okay") and d.mode == "talk"  # no offer to play straight after
    assert say(d, "let's play the question game").startswith(START_GAME) and d.mode == "game"  # back when ready


@pytest.mark.parametrize("said", [
    "I will tell my dad", "Okay, I will tell them later. Thank you.", "Thank you", "ok thank you doll",
    "I'm going to tell my mom tonight", "I already told my teacher", "Yes, I will.",
])
def test_after_a_worry_telling_a_grown_up_gets_warm_words(db, said):
    llm = TalkLLM()
    d = doll(db, llm)
    opening(d)
    say(d, "a stranger gave me candy")
    asked = len(llm.prompts)
    assert say(d, said) == TOLD_A_GROWN_UP
    assert len(llm.prompts) == asked  # fixed words, the chat model is not asked
    assert len(db.alerts(d._tutor._child)) == 1  # no second alert


def test_after_a_worry_in_the_game_too(db):
    d = doll(db)
    opening(d)
    say(d, "let's play")
    say(d, "a stranger gave me candy")
    assert say(d, "Okay, I will tell my dad") == TOLD_A_GROWN_UP


def test_the_warm_words_only_come_right_after_a_worry(db):
    d = doll(db)
    opening(d)
    assert say(d, "I will tell my dad") != TOLD_A_GROWN_UP  # no worry before: ordinary talk
    say(d, "a stranger gave me candy")
    say(d, "I like cats")
    say(d, "and dogs")
    assert say(d, "I will tell my dad") != TOLD_A_GROWN_UP  # two turns later: ordinary talk again


def test_a_new_worry_right_after_is_still_caught(db):
    d = doll(db)
    opening(d)
    say(d, "a stranger gave me candy")
    out = say(d, "I will tell my dad but my dad hits me")
    assert out != TOLD_A_GROWN_UP and "grown-up" in out
    assert sorted(a["kind"] for a in db.alerts(d._tutor._child)) == ["serious", "stranger"]


def test_goodbye_after_a_worry_still_ends_the_session(db):
    d = doll(db)
    opening(d)
    say(d, "a stranger gave me candy")
    say(d, "Thank you, that was fun. Bye bye!")
    assert d.said_goodbye
