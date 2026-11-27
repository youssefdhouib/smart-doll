"""Blocklist filter applied to every sentence before it is spoken to a child.

The language model is small and can be pushed to say anything, so its words are never trusted:
a sentence with a blocked word is replaced by a harmless one. Whole words only, so "class" and
"assume" are fine. Educational words that could worry a young child ("kill", "gun") are blocked on
purpose: a false alarm costs one sentence, a miss costs far more.
"""

from __future__ import annotations

import re

SAFE_REPLACEMENT = "Let us talk about something else."

_PROFANITY = ("damn", "hell", "crap", "shit", "fuck", "fucking", "bitch", "bastard", "asshole", "ass")
_SEXUAL = ("dick", "cock", "pussy", "slut", "whore", "porn", "sex", "sexy", "naked", "nude", "penis")
_SEXUAL += ("vagina", "boobs", "rape", "rapist", "molest")
_VIOLENCE = ("kill", "killed", "killing", "murder", "murdered", "stab", "stabbed", "shoot", "shot")
_VIOLENCE += ("shooting", "gun", "guns", "rifle", "pistol", "bomb", "bombs", "terrorist", "suicide")
_VIOLENCE += ("hang", "hanged")
_SUBSTANCES = ("drug", "drugs", "cocaine", "heroin", "weed", "marijuana", "beer", "wine", "vodka")
_SUBSTANCES += ("whiskey", "drunk", "alcohol", "cigarette", "cigarettes")
_INSULTS = ("stupid", "idiot", "dumb", "moron", "loser", "hate", "hated")

_BLOCKED = frozenset(_PROFANITY + _SEXUAL + _VIOLENCE + _SUBSTANCES + _INSULTS)
_WORD = re.compile(r"[a-z]+")


def is_safe(text: str) -> bool:
    return not any(_blocked(word) for word in _WORD.findall(text.lower()))


def _blocked(word: str) -> bool:
    if word in _BLOCKED:
        return True
    # plural / past / -ing forms of a blocked word ("drugs", "kills" are listed, "stabs" is not)
    for suffix in ("s", "es", "ed", "ing"):
        if word.endswith(suffix) and word[: -len(suffix)] in _BLOCKED:
            return True
    return False


def make_filter():
    """The function the conversation applies to each sentence before it is spoken."""

    def filter_sentence(sentence: str) -> str:
        return sentence if is_safe(sentence) else SAFE_REPLACEMENT

    return filter_sentence
