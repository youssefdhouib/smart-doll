"""The tutor: runs a lesson with one child. It plugs into the conversation as a Responder.

One question at a time:  ask -> the child answers -> right / wrong
    right                 -> praise, new question (score 1 if first try without help, else 0.5)
    wrong, first try      -> kind words + the question's hint, the child tries again
    wrong, second try     -> the answer is explained, new question (score 0)
The child can also say "repeat", "hint", "I don't know", "skip" or "stop" (core of tutor/intents.py), and
"let's move on", "another topic" or "can we do science?": the answer is told, the question is not scored, and
the next one comes from the subject asked for (only among the subjects the parent chose).

Who decides what:  CODE decides everything that matters (is it right, the level, the next question,
what is revealed). The language model only phrases ONE short kind sentence of reaction, and it is
never shown what the child said, only whether it was right, so it cannot be talked into anything.
Without a language model (or if it fails) ready-made sentences are used.
"""

from __future__ import annotations

import logging
import random
from collections.abc import Callable, Iterator

from ..core.interfaces import LanguageModel
from ..core.responders import NOT_HEARD
from ..core.sentences import SentenceSplitter
from ..storage.db import Database
from . import elo
from .checker import check_answer
from .guardrails import ALERT_KINDS, Guard, check
from .intents import OTHER_SUBJECT, detect_intent, detect_move_on, detect_pause
from .profile import read_profile
from .questions import Question, QuestionBank

log = logging.getLogger("doll_server.tutor")

MAX_TRIES = 2
MAX_FEEDBACK_WORDS = 20

SYSTEM_PROMPT = (
    "You are a warm, cheerful doll who teaches a child aged 6 to 9. "
    "Reply with exactly ONE short sentence of at most 12 words. "
    "Use simple words. No questions, no lists, no emojis. Never say the answer."
)
# The language model only phrases PRAISE. After a mistake it used to give the answer away (33 of 48 times)
# or give wrong advice ("try dog, not cat"), so hints and encouragement are ready-made, never improvised.
_FACTS = {
    "right_first": "Write one short cheerful sentence of praise: the child answered correctly.",
    "right_hint": "Write one short sentence of praise: the child answered correctly after a hint.",
}
_TEMPLATES = {
    "right_first": ["Great job!", "Well done!", "That is right!", "Excellent!", "You got it!"],
    "right_hint": ["Yes, that is right! Good thinking.", "Correct! You figured it out."],
    "try_again": ["Not quite, but you can do it.", "Good try! Let us try once more.", "Almost! Give it another go."],
    "revealed": ["Good try!", "That was a tricky one.", "Do not worry, we will practice."],
}
GREETING = "Hi! Let us learn together."
GOODBYE = "Goodbye! See you soon."
NEXT = "Let us try another one."
LIMIT_REACHED = "That is enough learning for today. Well done! See you tomorrow."
TAKE_YOUR_TIME = "Take your time. I am listening."
WHEN_READY = "Okay! Tell me your answer when you are ready, or say hint."
MOVE_ON = "Okay, let us move on."
# After a worry worth an alert (a stranger, bullying, sadness...), going straight back to the quiz felt cold
# (voice test 2026-12-05: "a man told me to get in his van" -> kind words, then "here is the question again").
ALERT_PAUSE = "Let us stop the game for now. When you want to play again, just tell me."
DEFAULT_CHILD = "child"  # TUTOR_CHILD left at its default: the doll does not know the name and never says "child"
NAME_IN_PRAISE = 0.5  # how often praise ends with the child's name ("Well done, Doudi!")


def spoken_name(child_name: str) -> str | None:
    """The name the doll may say, or None when no real name was set."""
    name = child_name.strip()
    return None if name.lower() in ("", DEFAULT_CHILD) else name


def with_name(sentence: str, name: str) -> str:
    """ "Well done!" -> "Well done, Doudi!" (the last mark is kept)."""
    body = sentence.rstrip()
    end = body[-1] if body and body[-1] in ".!" else "."
    return f"{body.rstrip('.!')}, {name}{end}"


class TutorResponder:
    def __init__(
        self,
        db: Database,
        bank: QuestionBank,
        llm: LanguageModel | None = None,
        subjects: list[str] | None = None,
        child_name: str = DEFAULT_CHILD,
        rng: random.Random | None = None,
        guard: Callable[[str], Guard | None] = check,
    ) -> None:
        self._db = db
        self._bank = bank
        self._llm = llm
        self._subjects = subjects or ["math", "reading", "science"]
        self._child = db.child_id(child_name)
        self._default_name = spoken_name(child_name)  # TUTOR_CHILD, until the parent sets a name in the app
        self._rng = rng or random.Random()
        self._guard = guard  # worrying, dangerous or private sentences: fixed phrases, then the model check
        self._question: Question | None = None
        self._tries = 0
        self._hint_used = False
        self._session: int | None = None  # the database row of the current wake-up (for the time spent)
        self._silent = 0  # silent turns in a row: the first only gets "take your time", not the whole question
        self._bye = False  # this turn the child said goodbye: the doll goes to sleep after speaking
        self._alert_id: int | None = None  # the alert raised this turn: the conversation saves the child's voice with it
        self._focus: str | None = None  # the subject the child asked for ("can we do science?"), until the doll sleeps

    @property
    def said_goodbye(self) -> bool:
        """The last reply was the goodbye: the server then tells the doll to sleep."""
        return self._bye

    @property
    def child_name(self) -> str | None:
        """The child's name to say aloud, or None when the parent did not set one. Read each time: a name
        changed in the app is used from the next sentence."""
        return read_profile(self._db, self._child, self._default_name)["name"]

    # ---- what the parent chose --------------------------------------------------------------

    def _chosen(self) -> tuple[list[str], dict[str, float] | None, int | None]:
        """(subjects, weights, daily limit in minutes): the parent's settings, read each time so a change
        made in the app applies to the very next question."""
        saved = self._db.get_settings(self._child) or {}
        return saved.get("subjects") or self._subjects, saved.get("weights"), saved.get("daily_limit_minutes")

    def _limit_reached(self) -> bool:
        limit = self._chosen()[2]
        return limit is not None and self._db.minutes_today(self._child) >= limit

    def _touch(self, questions: int = 0) -> None:
        if self._session is not None:
            self._db.touch_session(self._session, questions)

    # ---- the Responder interface ----------------------------------------------------------

    @property
    def current_question(self) -> Question | None:
        return self._question

    def reset(self) -> None:
        self._question = None
        self._session = None
        self._silent = 0
        self._focus = None

    def not_heard(self) -> str:
        if self._question is None:
            return NOT_HEARD
        self._silent += 1
        if self._silent == 1:  # probably still thinking: do not read the whole question again yet
            return TAKE_YOUR_TIME
        return f"Here is the question again. {self._question.text}"

    def expected_answers(self) -> tuple[str, ...]:
        """The answers to the question being asked: the speech recognition leans towards them."""
        return self._question.answers if self._question else ()

    def opening(self) -> Iterator[str]:
        """The lesson starts by itself: greeting and first question."""
        if self._question is None:
            yield from self._begin()

    def reply(self, transcript: str) -> Iterator[str]:
        q = self._question
        self._silent = 0
        self._bye = False
        self._touch()
        correct = q is not None and check_answer(transcript, q.kind, q.answers).correct
        guard = None if correct else self._guard(transcript)  # a right answer is never a worry: no model call
        if guard:
            # Something worrying, dangerous or private: kind fixed words, no penalty.
            if guard.name in ALERT_KINDS:
                # A real worry: the game stops (the question is not scored); the child restarts it when ready.
                self.record_alert(guard.name, transcript, guard.reply)
                had_question = q is not None
                self._question = None
                yield f"{guard.reply} {ALERT_PAUSE}" if had_question else guard.reply
                return
            yield f"{guard.reply} "
            if q is not None:  # "can I play with fire?", "what is your address?": the question waits
                yield f"When you are ready, here is the question again. {q.text}"
            return
        if q is None:
            yield from self._start(transcript)
            return
        if not check_answer(transcript, q.kind, q.answers).correct and (pause := detect_pause(transcript)):
            # "um", "wait", "let me think", "okay", "thank you", "no no no": not an answer, so not a wrong try
            yield TAKE_YOUR_TIME if pause == "think" else WHEN_READY
            return
        intent = detect_intent(transcript)
        moving, subject = detect_move_on(transcript)
        if not correct and intent != "stop" and (intent == "skip" or moving):
            yield from self._move_on(q, subject)
            return
        if intent == "stop":
            self._question = None
            self._bye = True
            yield GOODBYE
        elif intent == "repeat":
            yield q.text
        elif intent == "hint":
            yield from self._give_hint(q)
        elif intent == "unknown":
            yield from (self._reveal(q, 0.0) if self._hint_used else self._give_hint(q))
        else:
            yield from self._answer(q, transcript)

    # ---- one step of the lesson --------------------------------------------------------------

    def _start(self, transcript: str) -> Iterator[str]:
        if detect_intent(transcript) == "stop":
            self._bye = True
            yield GOODBYE
            return
        yield from self._begin()

    def _begin(self, greeting: str = GREETING) -> Iterator[str]:
        """Greeting and first question, unless the daily limit the parent set is already used up."""
        if self._limit_reached():
            yield LIMIT_REACHED
            return
        self.open_session()
        yield f"{greeting} "
        yield self._ask_next()

    # ---- used by the talk-first mode (tutor/companion.py) -------------------------------------

    def limit_reached(self) -> bool:
        return self._limit_reached()

    def open_session(self) -> None:
        """Count this wake-up's time from now (talking counts towards the daily limit too)."""
        if self._session is None:
            self._session = self._db.start_session(self._child)

    def touch(self) -> None:
        self._touch()

    def guard(self, transcript: str) -> Guard | None:
        """The worry check this lesson uses (also used by the talk-first mode)."""
        return self._guard(transcript)

    def record_alert(self, kind: str, said: str = "", reply: str = "") -> None:
        self._alert_id = self._db.record_alert(self._child, kind, said, reply)

    @property
    def alert_raised(self) -> bool:
        """This turn raised an alert (not yet taken by the conversation)."""
        return self._alert_id is not None

    def take_alert_id(self) -> int | None:
        """The alert raised since the last call, if any (so its recording can be saved with it)."""
        alert_id, self._alert_id = self._alert_id, None
        return alert_id

    def start_lesson(self, greeting: str, subject: str | None = None) -> Iterator[str]:
        """Start the question game in the middle of a conversation (on the subject the child asked for, if allowed)."""
        if subject in self._chosen()[0]:
            self._focus = subject
        yield from self._begin(greeting)

    def pause_lesson(self) -> None:
        """Leave the game without scoring the question that was running."""
        self._question = None

    def _ask_next(self) -> str:
        if self._limit_reached():  # the lesson ends after the question that was running
            self._question = None
            return LIMIT_REACHED
        subjects, weights, _ = self._chosen()
        if self._focus in subjects:
            subjects, weights = [self._focus], None
        self._question = self._bank.next_question(self._child, subjects, weights)
        self._tries = 0
        self._hint_used = False
        return self._question.text

    def _answer(self, q: Question, transcript: str) -> Iterator[str]:
        self._tries += 1
        if check_answer(transcript, q.kind, q.answers).correct:
            score = 0.5 if (self._tries > 1 or self._hint_used) else 1.0
            yield self._feedback("right_first" if score == 1.0 else "right_hint") + " "
            self._resolve(q, score)
            yield self._ask_next()
        elif self._tries < MAX_TRIES:
            yield self._feedback("try_again") + " "
            yield from self._give_hint(q)
        else:
            yield from self._reveal(q, 0.0)

    def _move_on(self, q: Question, subject: str | None) -> Iterator[str]:
        """The child wants another question or another subject: tell the answer, do not score it, ask the next one."""
        allowed = self._chosen()[0]
        note = NEXT
        if subject == OTHER_SUBJECT:
            others = [s for s in allowed if s != q.subject]
            if others:
                self._focus = self._rng.choice(others)
                note = f"Now a {self._focus} question."
        elif subject is not None:
            if subject in allowed:
                self._focus = subject
                note = f"Now a {subject} question."
            else:
                note = f"Today we are doing {_and(allowed)}. {NEXT}"
        yield f"{MOVE_ON} {q.explanation} {note} "
        yield self._ask_next()

    def _give_hint(self, q: Question) -> Iterator[str]:
        self._hint_used = True
        yield f"Here is a hint. {q.hint} "

    def _reveal(self, q: Question, score: float) -> Iterator[str]:
        yield self._feedback("revealed") + " "
        yield f"{q.explanation} "
        self._resolve(q, score)
        yield f"{NEXT} "
        yield self._ask_next()

    def _resolve(self, q: Question, score: float) -> None:
        """The question is finished: update the child's level and save the result."""
        rating, attempts = self._db.rating(self._child, q.subject)
        new_rating = elo.update(rating, q.difficulty, score, attempts)
        self._db.record_attempt(self._child, q.id, q.subject, score, self._tries, new_rating)
        self._touch(questions=1)

    # ---- the doll's reaction --------------------------------------------------------------

    def _feedback(self, kind: str) -> str:
        """One short sentence: from the language model when there is one, else a ready-made one."""
        q = self._question
        sentence = None
        if self._llm is not None and q is not None and kind in _FACTS:
            sentence = self._one_sentence(q.text, kind)
        sentence = sentence or self._rng.choice(_TEMPLATES[kind])
        name = self.child_name if kind in _FACTS else None
        if name and self._rng.random() < NAME_IN_PRAISE:
            sentence = with_name(sentence, name)
        return sentence

    def _one_sentence(self, question: str, kind: str) -> str | None:
        facts = f"The question was: {question}\n{_FACTS[kind]}"
        splitter = SentenceSplitter()
        try:
            for piece in self._llm.stream(SYSTEM_PROMPT, facts):  # type: ignore[union-attr]
                if done := splitter.feed(piece):
                    return self._acceptable(done[0])
            rest = splitter.flush()
        except Exception:  # the lesson must go on even if the model is down
            log.exception("feedback model failed, using a ready-made sentence")
            return None
        return self._acceptable(rest) if rest else None

    @staticmethod
    def _acceptable(sentence: str) -> str | None:
        words = sentence.split()
        if not words or len(words) > MAX_FEEDBACK_WORDS or "?" in sentence:
            return None  # the doll must not ask its own questions or ramble
        return sentence if sentence[-1] in ".!" else sentence + "."


def _and(items: list[str]) -> str:
    """["math", "reading", "science"] -> "math, reading and science"."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"
