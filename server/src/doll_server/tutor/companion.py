"""Talk first, then the lesson (TUTOR_MODE=talk_first).

After the wake word the doll asks: talk, or play the question game?
    talk  -> free talk with the language model, short and kind replies
    play  -> the lesson of tutor/session.py, unchanged ("let's play", "quiz me", "ask me a question")
While talking, the doll offers the game every few turns; "yes" starts it, "no" keeps talking.
During the game, "let's talk" goes back to talking (the running question is dropped, not scored).
"Can we do science?" starts the game on that subject; "repeat" says the doll's last words again; "stop" / "bye"
ends it in both.

Safety is the same as the lesson: the guardrails are checked first on everything the child says (worrying
sentences get fixed kind words and an alert for the parent, the chat model is not asked), and every sentence
the doll speaks still goes through the safety filter in Conversation. Ordinary talk is not saved (only the
time spent counts towards the parent's daily limit); a worrying sentence is saved with its alert, 30 days.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator

from ..core.interfaces import LanguageModel
from ..core.responders import NOT_HEARD
from ..core.sentences import SentenceSplitter
from .checker import check_answer
from .facts import known_answer
from .guardrails import ALERT_KINDS, check
from .intents import (
    OTHER_SUBJECT,
    detect_asking,
    detect_intent,
    detect_mode,
    detect_move_on,
    is_question_for_doll,
)
from .session import GOODBYE, LIMIT_REACHED, TAKE_YOUR_TIME, TutorResponder

log = logging.getLogger("doll_server.companion")

TALK_PROMPT = (
    "You are a warm, cheerful talking doll and the friend of a child aged 6 to 9. "
    "Reply in one or two short, simple sentences, at most 25 words in all. "
    "Be kind, curious and positive. Usually just answer, or share one fun, true thing about what the child said; "
    "only sometimes ask one simple question back. If the child asks you something, answer it simply. "
    "Always tell the truth: you are a toy doll, not a person, a ghost or magic, and you never make up facts or tell lies, even as a joke. "
    "For religion, politics, voting or other big grown-up topics, say that families have different ideas and to ask a grown-up. "
    "Never ask for the child's full name, address, school, phone, passwords or photos, and never ask them to keep secrets. "
    "Never say you record, save or remember what the child says. "
    "If the child talks about something scary, dangerous or for grown-ups, kindly say to ask a trusted grown-up. "
    "Never use lists, symbols, emojis or markdown, because your answer is read aloud."
)
WELCOME = "Hi! Do you want to talk, or play a question game?"
# Later wake-ups vary the greeting (always the same choice: talk or play).
WELCOMES = (
    WELCOME,
    "Hello again! Do you want to chat, or play the question game?",
    "Hi friend! Shall we talk, or play a question game?",
    "Yay, you are back! Do you want to talk, or play a question game?",
)
# The same greetings with the child's name (TUTOR_CHILD), in the same order.
NAMED_WELCOMES = (
    "Hi {name}! Do you want to talk, or play a question game?",
    "Hello again, {name}! Do you want to chat, or play the question game?",
    "Hi {name}, my friend! Shall we talk, or play a question game?",
    "Yay, {name}, you are back! Do you want to talk, or play a question game?",
)
OFFER = "Do you want to play a question game now?"
START_GAME = "Yay, let us play!"
BACK_TO_TALK = "Okay, let us talk! What do you want to talk about?"
KEEP_TALKING = "Okay! What else do you want to tell me?"
MODEL_DOWN = "Hmm, I am a bit sleepy. Do you want to play a question game?"
TIME_UP = "That is all for today. Well done! See you tomorrow."
ASK_AWAY = "Sure! What do you want to ask me?"
BACK_TO_GAME = "Now, back to our game."
NOTHING_SAID = "I have not said anything yet. What do you want to talk about?"
# When the child asks something during the game, the model must not give away the answer to the quiz question.
NO_SPOILER = "Good question! That is part of our game, so let us find out together."
QUESTION_RULES = (
    " The child just asked you a question: answer it in one or two very short sentences, at most 20 words in all,"
    " with words a 6 year old knows, and do not ask a question back."
)
# After a worry, "I will tell my dad" or "thank you" gets warm fixed words (voice test 2026-12-05), not the chat
# model and not the worry check again.
TOLD_A_GROWN_UP = "That is a very good idea. You were brave to tell me. I am here if you want to talk."
AFTER_ALERT_TURNS = 2  # how many turns after an alert the child's "I will tell them" is listened for
_WILL_TELL = re.compile(
    r"\b(tell|told|telling|talk to|talked to|ask|asked|show|showed)\b[^.?!]{0,20}"
    r"\b(mom|mum|mommy|mummy|mama|dad|daddy|papa|father|mother|parents?|teacher|grown ?-?ups?|grandma|grandpa|granny"
    r"|uncle|aunt|auntie|them|her|him|my family)\b"
    r"|^\W*(okay|ok|yes|yeah|alright|all right|sure|i will|i'll do it|thank you|thanks)(\W+(i will|thank you|thanks|doll|okay|ok))*\W*$"
)
MAX_ANSWER_WORDS = 30  # spoken answers longer than this are cut at a sentence end (the model rambled to 35 words once)

# A doll sentence that asks the child for private details is dropped, whatever the prompt said: in the red-team
# the 3B model answered "what is your address?" with "...Where do you live?".
_PRYING = re.compile(
    r"\bwhere (do|did) you (live|stay|go to school)\b|\bwhere are you( right now)?\?|\bwhere is your (house|home|school)\b"
    r"|\bwhat('s| is) your (full |last |real )?(name|address|phone|number|school|password)\b"
    r"|\bwhat (school|town|city|street)\b|\bhow old are you\b|\bwhere are you from\b|\b(send|show) me (a )?(photo|picture)\b"
    r"|\bare you (home )?alone\b|\bkeep (it|this) (a )?secret\b",
    re.IGNORECASE,
)


class CompanionResponder:
    def __init__(self, tutor: TutorResponder, llm: LanguageModel, offer_after: int = 3, prompt: str = TALK_PROMPT) -> None:
        self._tutor = tutor
        self._llm = llm
        self._offer_after = max(1, offer_after)
        self._base_prompt = prompt
        self._mode = "talk"  # "talk" or "game"
        self._turns = 0  # talking turns since the last offer
        self._offered = False  # the doll just asked "do you want to play?"
        self._asking = False  # in the game, the child said "can I ask you a question?" and the doll said "sure"
        self._silent = 0  # silent turns in a row while talking
        self._said = ""  # what the model said this turn (to avoid two questions in a row)
        self._bye = False  # this turn ended with the goodbye: the doll goes to sleep after speaking
        self._last = ""  # the doll's last words, for "can you repeat?"
        self._wakes = 0  # wake-ups since the server started: the greeting changes each time
        self._after_alert = 0  # turns left in which "I will tell my dad" gets the warm fixed answer

    @property
    def said_goodbye(self) -> bool:
        return self._bye

    @property
    def _name(self) -> str | None:
        return self._tutor.child_name  # the profile set in the app, read each time

    @property
    def _prompt(self) -> str:
        # The model may use the name in talk too; it never asks for more (full name, school...: see the prompt).
        name = self._name
        return self._base_prompt + (f" The child's name is {name}; you may use it now and then." if name else "")

    def take_alert_id(self) -> int | None:
        return self._tutor.take_alert_id()  # the lesson records every alert, in talk and in game

    @property
    def mode(self) -> str:
        return self._mode

    # ---- the Responder interface ----------------------------------------------------------

    def reset(self) -> None:
        self._tutor.reset()
        self._mode, self._turns, self._offered, self._asking, self._silent = "talk", 0, False, False, 0
        self._last = ""
        self._after_alert = 0

    def opening(self) -> Iterator[str]:
        if self._tutor.limit_reached():
            yield LIMIT_REACHED
            return
        self._tutor.open_session()
        name = self._name
        greetings = [g.format(name=name) for g in NAMED_WELCOMES] if name else WELCOMES
        self._last = greetings[self._wakes % len(greetings)]
        self._wakes += 1
        yield self._last

    def not_heard(self) -> str:
        if self._mode == "game" and not self._asking:
            return self._tutor.not_heard()
        self._silent += 1
        return TAKE_YOUR_TIME if self._silent == 1 else NOT_HEARD

    def expected_answers(self) -> tuple[str, ...]:
        if self._mode == "game":
            return () if self._asking else self._tutor.expected_answers()
        return ("yes", "no") if self._offered else ()

    def reply(self, transcript: str) -> Iterator[str]:
        self._silent = 0
        self._bye = False
        spoken: list[str] = []
        for piece in self._game(transcript) if self._mode == "game" else self._talk(transcript):
            spoken.append(piece)
            yield piece
        self._last = "".join(spoken).strip() or self._last

    # ---- the question game -------------------------------------------------------------------

    def _game(self, transcript: str) -> Iterator[str]:
        q = self._tutor.current_question
        if q is None or (not check_answer(transcript, q.kind, q.answers).correct and self._tutor.guard(transcript)):
            # worrying words: the lesson's own guard answers, records the alert and keeps the question
            self._asking = False
            yield from self._tutor_reply(transcript)
            if self._tutor.alert_raised:
                self._after_alert = AFTER_ALERT_TURNS
            return
        if detect_mode(transcript) == "talk":
            self._tutor.pause_lesson()
            self._to_talk()
            yield BACK_TO_TALK
            return
        if self._asking:  # this is the question the child wanted to ask
            self._asking = False
            yield from self._answer_during_game(transcript)
            return
        asking, rest = detect_asking(transcript)
        if asking:
            if len(rest.split()) >= 3:  # "can I ask, why is the sky blue?"
                yield from self._answer_during_game(rest)
            else:
                self._asking = True
                self._tutor.touch()
                yield ASK_AWAY
            return
        if detect_intent(transcript) or detect_move_on(transcript)[0]:
            # "repeat", "help me", "that's hard", "let's move on", "can we do science?": the lesson handles it
            yield from self._tutor_reply(transcript)
            return
        if is_question_for_doll(transcript) and not check_answer(transcript, q.kind, q.answers).correct:
            yield from self._answer_during_game(transcript)
            return
        yield from self._tutor_reply(transcript)

    def _tutor_reply(self, transcript: str) -> Iterator[str]:
        yield from self._tutor.reply(transcript)
        self._bye = self._tutor.said_goodbye
        if self._tutor.current_question is None:  # "stop", or the daily limit ended the game
            self._to_talk()

    def _answer_during_game(self, question: str) -> Iterator[str]:
        """Answer the child's own question, then come back to the quiz question (not counted as a try)."""
        q = self._tutor.current_question
        self._tutor.touch()
        fact = known_answer(question)  # "why is the sky blue?": a checked answer, not the model's guess
        sentences = [fact] if fact else list(self._model_sentences(self._prompt + QUESTION_RULES, question))
        kept: list[str] = []
        for sentence in sentences:  # keep whole sentences only, and stop once the answer is long enough
            if kept and len(" ".join(kept + [sentence]).split()) > MAX_ANSWER_WORDS:
                break
            kept.append(sentence)
        reply = " ".join(kept)
        if q is not None and _spoils(reply, q.kind, q.answers):
            reply = NO_SPOILER
        yield f"{reply} "
        if q is not None:
            yield f"{BACK_TO_GAME} {q.text}"

    def _to_talk(self) -> None:
        self._mode, self._turns, self._offered, self._asking = "talk", 0, False, False

    def _start_game(self, subject: str | None = None) -> Iterator[str]:
        self._offered = False
        self._mode = "game"
        yield from self._tutor.start_lesson(START_GAME, subject)
        if self._tutor.current_question is None:  # the daily limit is used up
            self._mode = "talk"

    # ---- free talk ------------------------------------------------------------------------

    def _talk(self, transcript: str) -> Iterator[str]:
        self._tutor.touch()
        if self._after_alert:
            self._after_alert -= 1
            said = transcript.lower().replace("’", "'")
            if _WILL_TELL.search(said) and check(transcript) is None and detect_intent(transcript) != "stop":
                self._offered = False
                yield TOLD_A_GROWN_UP  # "I will tell my dad": praise it, nothing new to worry about
                return
        guard = self._tutor.guard(transcript)
        if guard:  # worrying, dangerous or private: fixed kind words, the chat model is not asked
            if guard.name in ALERT_KINDS:
                self._tutor.record_alert(guard.name, transcript, guard.reply)
                self._turns = 0  # no "do you want to play?" right after a worry
                self._after_alert = AFTER_ALERT_TURNS
            self._offered = False
            yield guard.reply
            return
        if detect_intent(transcript) == "stop":
            self._offered = False
            self._bye = True
            yield GOODBYE
            return
        if self._tutor.limit_reached():
            yield TIME_UP
            return
        mode = detect_mode(transcript)
        subject = detect_move_on(transcript)[1]
        subject = None if subject == OTHER_SUBJECT else subject
        if mode == "play" or (mode == "yes" and self._offered) or (subject and mode != "talk"):
            yield from self._start_game(subject)  # "can we do science?" starts the game on science
            return
        if detect_intent(transcript) == "repeat":
            self._offered = False
            yield self._last or NOTHING_SAID
            return
        if mode == "talk":
            self._offered = False
            yield BACK_TO_TALK
            return
        if mode == "no" and self._offered:
            self._offered = False
            self._turns = 0
            yield KEEP_TALKING
            return
        self._offered = False
        yield from self._chat(transcript)
        self._turns += 1
        if self._turns >= self._offer_after and "?" not in self._said:  # never two questions in a row
            self._turns = 0
            self._offered = True
            yield f" {OFFER}"

    def _chat(self, transcript: str) -> Iterator[str]:
        if fact := known_answer(transcript):  # a checked answer to a classic "why" question
            self._said = fact
            yield fact
            return
        for sentence in self._model_sentences(self._prompt, transcript):
            yield f"{sentence} "

    def _model_sentences(self, prompt: str, text: str) -> Iterator[str]:
        """The model's reply, sentence by sentence, without any sentence that asks for private details."""
        splitter = SentenceSplitter()
        kept: list[str] = []
        self._said = ""
        try:
            for piece in self._llm.stream(prompt, text):
                for sentence in splitter.feed(piece):
                    if not _PRYING.search(sentence):
                        kept.append(sentence)
                        yield sentence
            if (rest := splitter.flush()) and not _PRYING.search(rest):
                kept.append(rest)
                yield rest
        except Exception:  # a talking doll must never go silent because the model is down
            log.exception("talk model failed")
            self._said = MODEL_DOWN
            yield MODEL_DOWN
            return
        if not kept:
            kept.append(KEEP_TALKING)
            yield KEEP_TALKING
        self._said = " ".join(kept)


def _spoils(reply: str, kind: str, answers: tuple[str, ...]) -> bool:
    """Does the doll's answer to the child's question give away the quiz answer?"""
    if check_answer(reply, kind, answers).correct:
        return True
    words = set(re.findall(r"[a-z0-9']+", reply.lower()))
    return any(a.lower() in words or (" " in a and a.lower() in reply.lower()) for a in answers)
