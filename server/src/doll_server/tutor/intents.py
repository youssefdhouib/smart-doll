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


# ---- talk-first mode: switching between free talk and the question game ---------------------------
# Whole-sentence patterns only, so "I want to play football" or "my sister talks a lot" do not switch.
_PLEASE = r"(?: please| now| again)*"
_ASK = r"(?:let's|lets|let us|can we|could we|i want to|i wanna|wanna|i'd like to)"
_GAME = r"(?: (?:a|the|another))?(?: (?:question|questions|quiz|learning))?(?: game| games)?"
_PLAY = [
    re.compile(rf"^(?:{_ASK} )?play{_GAME}{_PLEASE}$"),
    re.compile(rf"^(?:(?:a|the) )?(?:question|questions|quiz|learning) (?:game|games){_PLEASE}$"),
    re.compile(rf"^(?:(?:a|the) )?(?:game|quiz|questions){_PLEASE}$"),
    re.compile(rf"^(?:can you |please |could you )?(?:quiz me|ask me (?:a |some |another |more )?questions?){_PLEASE}$"),
    re.compile(rf"^(?:{_ASK} )?(?:learn|do (?:a|the) quiz|do questions|do some questions){_PLEASE}$"),
]
_TALK = [
    re.compile(rf"^(?:{_ASK} )?(?:just )?(?:talk|chat)(?: (?:with me|to me|together|a bit|instead))*{_PLEASE}$"),
    re.compile(rf"^(?:talking|chatting|no more questions|stop the (?:game|quiz)){_PLEASE}$"),
]
_YES = re.compile(r"^(?:yes|yeah|yep|yup|ok|okay|sure|yay|alright|all right|let's go|lets go|why not)(?: (?:yes|please|okay|ok|let's go|lets go|sure))*$")
_NO = re.compile(r"^(?:no|nope|nah|not now|no thanks|no thank you|maybe later|later)(?: (?:please|thanks|thank you))*$")


def _words(transcript: str) -> str:
    return " ".join(_WORD.findall(transcript.lower().replace("’", "'")))


def detect_mode(transcript: str) -> str | None:
    """"play" (start the question game), "talk" (free talk), "yes", "no", or None for anything else."""
    text = _words(transcript)
    if not text:
        return None
    if any(p.match(text) for p in _PLAY):
        return "play"
    if any(p.match(text) for p in _TALK):
        return "talk"
    if _YES.match(text):
        return "yes"
    if _NO.match(text):
        return "no"
    return None
