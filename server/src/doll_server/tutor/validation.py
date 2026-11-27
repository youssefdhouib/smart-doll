"""Quality gate for a new question (typed in the parent app, or read from a worksheet).

The same rules that the tests apply to the starter bank, so a question that passes here behaves like
the ones that are already in it: the hint never gives the answer away, the spoken explanation does
contain the answer, a child who only repeats the question is not marked right, and every sentence
is safe to speak to a child.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import Any

from .checker import check_answer
from .safety import is_safe

SUBJECTS = ("math", "reading", "science")
LEVELS = range(1, 6)
KINDS = ("number", "word")
MAX_TEXT = 200
MAX_ANSWERS = 12


def clean_question(data: dict[str, Any]) -> dict[str, Any]:
    """Tidy what a person typed: trimmed text, lower-case answers without duplicates."""
    answers = []
    for answer in data.get("answers") or []:
        value = str(answer).strip().lower()
        if value and value not in answers:
            answers.append(value)
    return {
        "subject": str(data.get("subject", "")).strip().lower(),
        "level": data.get("level"),
        "kind": str(data.get("kind", "")).strip().lower(),
        "text": str(data.get("text", "")).strip(),
        "answers": answers,
        "hint": str(data.get("hint", "")).strip(),
        "explanation": str(data.get("explanation", "")).strip(),
    }


def validate_question(q: dict[str, Any], existing_texts: Collection[str] = ()) -> list[str]:
    """Everything wrong with an (already cleaned) question, as plain sentences. Empty = it is good."""
    problems: list[str] = []
    if q["subject"] not in SUBJECTS:
        problems.append(f"subject must be one of {', '.join(SUBJECTS)}")
    if not isinstance(q["level"], int) or isinstance(q["level"], bool) or q["level"] not in LEVELS:
        problems.append("level must be a whole number from 1 (easy) to 5 (hard)")
    if q["kind"] not in KINDS:
        problems.append("kind must be 'number' (the child says a number) or 'word'")
    for field in ("text", "hint", "explanation"):
        if not q[field]:
            problems.append(f"{field} is required")
        elif len(q[field]) > MAX_TEXT:
            problems.append(f"{field} is too long (more than {MAX_TEXT} characters): the doll reads it aloud")
        elif not is_safe(q[field]):
            problems.append(f"{field} contains a word that is not suitable for children")
    if q["text"] and q["text"].lower() in {t.lower() for t in existing_texts}:
        problems.append("this question is already in the bank")
    if not q["answers"]:
        problems.append("at least one accepted answer is required")
    elif len(q["answers"]) > MAX_ANSWERS:
        problems.append(f"too many accepted answers (more than {MAX_ANSWERS})")
    # The content checks need a readable question (not an empty text or answer list); a wrong level or
    # subject must not hide them: a parent should see everything that is wrong in one go.
    if q["kind"] not in KINDS or not (q["answers"] and q["text"] and q["hint"] and q["explanation"]):
        return problems
    if len(q["answers"]) > MAX_ANSWERS or any(len(f) > MAX_TEXT for f in (q["text"], q["hint"], q["explanation"])):
        return problems

    kind, answers = q["kind"], tuple(q["answers"])
    if kind == "number" and not all(a.isdigit() for a in answers):
        problems.append("a number question needs answers written as digits, for example 12")
    hint_words = set(re.findall(r"[a-z0-9]+", q["hint"].lower()))
    leaked = [a for a in answers if len(a) > 2 and a in hint_words]
    if leaked:
        problems.append(f"the hint gives the answer away ({', '.join(leaked)})")
    for answer in answers:
        if not check_answer(answer, kind, answers).correct:
            problems.append(f"the answer '{answer}' is not recognised as correct")
    if not check_answer(q["explanation"], kind, answers).correct:
        problems.append("the explanation must contain the answer, because the doll says it when it reveals the answer")
    if check_answer(q["text"], kind, answers).correct:
        problems.append("a child who only repeats the question would be marked right: change the question or the answers")
    return problems
