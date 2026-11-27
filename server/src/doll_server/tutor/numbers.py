"""Finds the numbers in what a child said: "5", "five", "twenty one", "two hundred".

Speech recognition sometimes writes a number as a word and sometimes as digits, and children
mispronounce some of them, so both forms and a few sound-alikes are understood.
"""

from __future__ import annotations

import re

_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}  # fmt: skip
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90,
}  # fmt: skip
# Words that sound like a number. Only used when the question is a number question.
_SOUNDS_LIKE = {"won": 1, "to": 2, "too": 2, "for": 4, "fore": 4, "tree": 3, "free": 3, "ate": 8}

_TOKEN = re.compile(r"\d+|[a-z]+")


def extract_numbers(text: str, sounds_like: bool = False) -> list[int]:
    """Every number in the text, in the order they were said."""
    words = _TOKEN.findall(text.lower())
    numbers: list[int] = []
    i = 0
    while i < len(words):
        word = words[i]
        nxt = words[i + 1] if i + 1 < len(words) else ""
        value: int | None = None

        if word.isdigit():
            value = int(word)
        elif word in _UNITS:
            value = _UNITS[word]
        elif word in _TENS:
            value = _TENS[word]
            if nxt in _UNITS and _UNITS[nxt] < 10:  # "twenty one"
                value += _UNITS[nxt]
                i += 1
        elif sounds_like and word in _SOUNDS_LIKE:
            value = _SOUNDS_LIKE[word]
        elif word == "hundred":
            value = 100

        if value is not None:
            if 0 < value < 10 and words[i + 1 : i + 2] == ["hundred"]:  # "two hundred"
                value *= 100
                i += 1
            numbers.append(value)
        i += 1
    return numbers
