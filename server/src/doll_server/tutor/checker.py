"""Checks a spoken answer in code (never with the language model, which is not reliable enough).

Two kinds of questions:
- "number": the LAST number the child said must be the expected one ("two plus three is five").
- "word":   one of the accepted answers must appear in what the child said, spelling errors from
            the speech recognition are tolerated for longer words, and "not blue" is not "blue".
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from .numbers import extract_numbers

_WORD = re.compile(r"[a-z0-9']+")
_NEGATIONS = {"not", "no", "isnt", "isn't", "never", "dont", "don't", "wasnt", "wasn't"}
_SOUNDS_LIKE_MAX_WORDS = 3
_FUZZY_MIN_LETTERS = 5  # "cat" and "hat" differ by one letter but are different answers
_FUZZY_MIN_RATIO = 85


@dataclass(frozen=True)
class Verdict:
    correct: bool
    heard: str = ""  # the accepted answer that was recognised, if any


def check_answer(utterance: str, kind: str, accepted: tuple[str, ...]) -> Verdict:
    """Is what the child said one of the accepted answers?"""
    if kind == "number":
        return _check_number(utterance, accepted)
    return _check_words(utterance, accepted)


def _check_number(utterance: str, accepted: tuple[str, ...]) -> Verdict:
    wanted = {n for answer in accepted for n in extract_numbers(answer)}
    # "to" and "for" mean 2 and 4 only in a very short answer; in "I want to hurt myself" they are ordinary words
    said = extract_numbers(utterance, sounds_like=len(_tokens(utterance)) <= _SOUNDS_LIKE_MAX_WORDS)
    if said and said[-1] in wanted:  # the last number wins: "three... no, five"
        return Verdict(True, str(said[-1]))
    return Verdict(False)


def _tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower().replace("-", " "))


def _check_words(utterance: str, accepted: tuple[str, ...]) -> Verdict:
    said = _tokens(utterance)
    for answer in accepted:
        target = _tokens(answer)
        if not target:
            continue
        start = _find(said, target)
        if start is None:
            continue
        if any(word in _NEGATIONS for word in said[max(0, start - 3) : start]):
            return Verdict(False)  # "it is not blue"
        return Verdict(True, answer)
    return Verdict(False)


def _find(said: list[str], target: list[str]) -> int | None:
    """Position where the target words appear in what was said (exactly, or nearly for long words)."""
    n = len(target)
    phrase = " ".join(target)
    fuzzy_ok = len(phrase.replace(" ", "")) >= _FUZZY_MIN_LETTERS
    for start in range(len(said) - n + 1):
        window = said[start : start + n]
        if window == target:
            return start
        if fuzzy_ok and fuzz.ratio(" ".join(window), phrase) >= _FUZZY_MIN_RATIO:
            return start
    return None
