"""Understands the few things a child says that are not an answer: stop, repeat, hint, "I don't know", skip.

Done with plain word matching on SHORT sentences only, so a real answer that happens to contain
one of these words ("the stop sign is red") is not mistaken for a command.
"""

from __future__ import annotations

import re

_WORD = re.compile(r"[a-z']+")
MAX_WORDS = 8

_STOP_WORDS = {"stop", "bye", "goodbye", "quit", "enough"}
_REPEAT = ("repeat", "say it again", "say that again", "again please", "say again", "pardon", "what did you say")
_HINT = ("hint", "clue", "help")
_UNKNOWN = ("i don't know", "i do not know", "don't know", "dont know", "no idea", "not sure", "dunno", "i give up")
_SKIP = ("skip", "next question", "next one", "pass")


def detect_intent(transcript: str) -> str | None:
    """One of "stop", "repeat", "hint", "unknown", "skip", or None when it sounds like an answer."""
    words = _WORD.findall(transcript.lower())
    if not words or len(words) > MAX_WORDS:
        return None
    text = " ".join(words)
    if _STOP_WORDS & set(words):
        return "stop"
    if words == ["again"] or any(phrase in text for phrase in _REPEAT):
        return "repeat"
    if any(word in words for word in _HINT):
        return "hint"
    if any(phrase in text for phrase in _UNKNOWN):
        return "unknown"
    if any(phrase in text for phrase in _SKIP):
        return "skip"
    return None
