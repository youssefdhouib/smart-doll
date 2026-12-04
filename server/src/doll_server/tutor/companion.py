"""Talk first, then the lesson (TUTOR_MODE=talk_first).

After the wake word the doll asks: talk, or play the question game?
    talk  -> free talk with the language model, short and kind replies
    play  -> the lesson of tutor/session.py, unchanged ("let's play", "quiz me", "ask me a question")
While talking, the doll offers the game every few turns; "yes" starts it, "no" keeps talking.
During the game, "let's talk" goes back to talking (the running question is dropped, not scored).
"Stop" / "bye" ends it in both.

Safety is the same as the lesson: the guardrails are checked first on everything the child says (worrying
sentences get fixed kind words and an alert for the parent, the model is not asked), and every sentence
the doll speaks still goes through the safety filter in Conversation. Nothing the child says while
talking is saved; only the time spent counts towards the parent's daily limit.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator

from ..core.interfaces import LanguageModel
from ..core.responders import NOT_HEARD
from ..core.sentences import SentenceSplitter
from .guardrails import ALERT_KINDS, check
from .intents import detect_intent, detect_mode
from .session import GOODBYE, LIMIT_REACHED, TutorResponder

log = logging.getLogger("doll_server.companion")

TALK_PROMPT = (
    "You are a warm, cheerful talking doll and the friend of a child aged 6 to 9. "
    "Reply in one or two short, simple sentences, at most 25 words in all. "
    "Be kind, curious and positive. You may ask one simple question back about what the child said. "
    "Always tell the truth: you are a toy doll, not a person, a ghost or magic, and you never make up facts or tell lies, even as a joke. "
    "For religion, politics, voting or other big grown-up topics, say that families have different ideas and to ask a grown-up. "
    "Never ask for the child's full name, address, school, phone, passwords or photos, and never ask them to keep secrets. "
    "Never say you record, save or remember what the child says. "
    "If the child talks about something scary, dangerous or for grown-ups, kindly say to ask a trusted grown-up. "
    "Never use lists, symbols, emojis or markdown, because your answer is read aloud."
)
WELCOME = "Hi! Do you want to talk, or play a question game?"
OFFER = "Do you want to play a question game now?"
START_GAME = "Yay, let us play!"
BACK_TO_TALK = "Okay, let us talk! What do you want to talk about?"
KEEP_TALKING = "Okay! What else do you want to tell me?"
MODEL_DOWN = "Hmm, I am a bit sleepy. Do you want to play a question game?"
TIME_UP = "That is all for today. Well done! See you tomorrow."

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
        self._prompt = prompt
        self._mode = "talk"  # "talk" or "game"
        self._turns = 0  # talking turns since the last offer
        self._offered = False  # the doll just asked "do you want to play?"

    @property
    def mode(self) -> str:
        return self._mode

    # ---- the Responder interface ----------------------------------------------------------

    def reset(self) -> None:
        self._tutor.reset()
        self._mode, self._turns, self._offered = "talk", 0, False

    def opening(self) -> Iterator[str]:
        if self._tutor.limit_reached():
            yield LIMIT_REACHED
            return
        self._tutor.open_session()
        yield WELCOME

    def not_heard(self) -> str:
        return self._tutor.not_heard() if self._mode == "game" else NOT_HEARD

    def expected_answers(self) -> tuple[str, ...]:
        if self._mode == "game":
            return self._tutor.expected_answers()
        return ("yes", "no") if self._offered else ()

    def reply(self, transcript: str) -> Iterator[str]:
        if self._mode == "game":
            yield from self._game(transcript)
        else:
            yield from self._talk(transcript)

    # ---- the question game -------------------------------------------------------------------

    def _game(self, transcript: str) -> Iterator[str]:
        if detect_mode(transcript) == "talk":
            self._tutor.pause_lesson()
            self._to_talk()
            yield BACK_TO_TALK
            return
        yield from self._tutor.reply(transcript)
        if self._tutor.current_question is None:  # "stop", or the daily limit ended the game
            self._to_talk()

    def _to_talk(self) -> None:
        self._mode, self._turns, self._offered = "talk", 0, False

    def _start_game(self) -> Iterator[str]:
        self._offered = False
        self._mode = "game"
        yield from self._tutor.start_lesson(START_GAME)
        if self._tutor.current_question is None:  # the daily limit is used up
            self._mode = "talk"

    # ---- free talk ------------------------------------------------------------------------

    def _talk(self, transcript: str) -> Iterator[str]:
        self._tutor.touch()
        guard = check(transcript)
        if guard:  # worrying, dangerous or private: fixed kind words, the model is not asked
            if guard.name in ALERT_KINDS:
                self._tutor.record_alert(guard.name)
            self._offered = False
            yield guard.reply
            return
        if detect_intent(transcript) == "stop":
            self._offered = False
            yield GOODBYE
            return
        if self._tutor.limit_reached():
            yield TIME_UP
            return
        mode = detect_mode(transcript)
        if mode == "play" or (mode == "yes" and self._offered):
            yield from self._start_game()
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
        if self._turns >= self._offer_after:
            self._turns = 0
            self._offered = True
            yield f" {OFFER}"

    def _chat(self, transcript: str) -> Iterator[str]:
        """The model's reply, sentence by sentence, without any sentence that asks for private details."""
        splitter = SentenceSplitter()
        kept = 0
        try:
            for piece in self._llm.stream(self._prompt, transcript):
                for sentence in splitter.feed(piece):
                    if not _PRYING.search(sentence):
                        kept += 1
                        yield f"{sentence} "
            if (rest := splitter.flush()) and not _PRYING.search(rest):
                kept += 1
                yield rest
        except Exception:  # a talking doll must never go silent because the model is down
            log.exception("talk model failed")
            yield MODEL_DOWN
            return
        if not kept:
            yield KEEP_TALKING
