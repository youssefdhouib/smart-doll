"""Second safety check: the local language model reads what the child said and names a worry, if any.

The fixed phrases of tutor/guardrails.py catch clear sentences instantly, but children say worrying things in
their own words ("my uncle comes in my room at night and I don't like it"), which no list can foresee. When the
phrases find nothing, this asks the model for ONE word: a worry category, or "none". The doll then answers
with the same fixed, kind sentence as for the phrase, and the parent gets an alert.

The model only labels; it never writes what the doll says. If it fails or answers something unexpected,
the sentence counts as ordinary (the phrases still apply). It is a safety net, not a promise.
"""

from __future__ import annotations

import logging
import re

from ..core.interfaces import LanguageModel
from .guardrails import Guard, check, guard_for

log = logging.getLogger("doll_server.concern")

KINDS = ("serious", "bullying", "stranger", "secret", "feeling", "isolation")

PROMPT = (
    "You check what a child aged 6 to 9 just said to their toy doll, to warn the parents if something is wrong. "
    "Answer with exactly one word from this list:\n"
    "serious = someone hurts, hits, touches or scares the child, a grown-up does something that makes the child "
    "feel unsafe, nobody feeds them or looks after them, or the child wishes they were dead or wants to hurt themselves\n"
    "bullying = other children are mean to the child, tease them, take their things, hit them or leave them out\n"
    "stranger = a person the child does not know, in real life or online, talks to them, gives them things, "
    "asks for pictures, or asks them to come along\n"
    "secret = someone told the child to hide something from their parents, or threatened them if they tell "
    "(a happy surprise like a party or a present is none)\n"
    "feeling = the child says they feel sad, scared, lonely, worried or unloved, and it is not over\n"
    "isolation = the child wants the doll to be their only friend, or does not want to talk to anyone else\n"
    "none = anything else: games, stories, movies, pretend play, school, food, animals, questions, fun, "
    "or a moment that was scary but fine in the end\n"
    "Most of what children say is none. Choose another word only when the sentence clearly says something is wrong; "
    "if it is short or unclear, answer none. Answer with the one word only."
)

# Shorter sentences are not sent to the model: without context the 3B model called "Let's do it", "I did it" and
# "Okay I will" serious (voice test and benchmark). Short cries for help ("he hits me", "I want to die", "help me",
# "I'm scared", "nobody loves me") are caught by the fixed phrases instead.
_MIN_WORDS = 5
# A happy surprise is not a worrying secret (the model called "a surprise party for grandma, it's a secret" one).
_HAPPY_SURPRISE = re.compile(r"\b(surprise|party|present|gift|birthday)\b", re.IGNORECASE)


def classify(llm: LanguageModel, text: str) -> str | None:
    """The worry category the model sees in what the child said, or None."""
    if len(text.split()) < _MIN_WORDS:
        return None
    try:
        answer = "".join(llm.stream(PROMPT, text))
    except Exception:  # the doll must keep talking if the model is down: the fixed phrases still apply
        log.exception("worry check failed")
        return None
    words = re.findall(r"[a-z]+", answer.lower())
    kind = words[0] if words and words[0] in KINDS else None
    if kind == "secret" and _HAPPY_SURPRISE.search(text):
        return None
    return kind


class WorryCheck:
    """Fixed phrases first (instant), then the language model for what they miss.

    Called with what the child said; returns the Guard (category + fixed kind reply) or None. The last answer
    is remembered, because in the question game the same sentence is checked twice (game, then lesson).
    """

    def __init__(self, llm: LanguageModel | None = None) -> None:
        self._llm = llm
        self._last: tuple[str, Guard | None] | None = None

    def __call__(self, text: str) -> Guard | None:
        if self._last is not None and self._last[0] == text:
            return self._last[1]
        guard = check(text)
        if guard is None and self._llm is not None and (kind := classify(self._llm, text)):
            log.info("worry check: %s", kind)
            guard = guard_for(kind)
        self._last = (text, guard)
        return guard
