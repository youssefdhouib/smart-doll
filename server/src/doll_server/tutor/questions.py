"""Picks the next question: close to the child's level, never the one just asked, failed ones come back."""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass

from ..storage.db import Database
from . import elo

RECENT_WINDOW = 6  # do not ask again any of the last N questions
RETRY_AFTER = 4  # a question answered wrongly may come back after this many other questions
RETRY_BOOST = 3.0
SPREAD = 150.0  # how far from the child's level a question may be and still be likely


@dataclass(frozen=True)
class Question:
    id: int
    subject: str
    level: int
    kind: str  # "number" or "word"
    text: str
    answers: tuple[str, ...]
    hint: str
    explanation: str

    @property
    def difficulty(self) -> float:
        return elo.difficulty_for_level(self.level)


class QuestionBank:
    def __init__(self, db: Database, rng: random.Random | None = None) -> None:
        self._db = db
        self._rng = rng or random.Random()

    def next_question(
        self, child_id: int, subjects: list[str], subject_weights: dict[str, float] | None = None
    ) -> Question:
        """Choose a subject (equal chances, or the parent's weights such as math 60 / science 40),
        then a question near the child's level in it."""
        pool = self._db.questions(subjects)
        if not pool:
            raise LookupError(f"no questions for subjects {subjects}")
        available = sorted({row["subject"] for row in pool})
        chances = [max(float((subject_weights or {}).get(s, 1.0)), 0.0) for s in available]
        subject = self._rng.choices(available, weights=chances if any(chances) else None, k=1)[0]
        rating, _ = self._db.rating(child_id, subject)
        recent = set(self._db.recent_question_ids(child_id, RECENT_WINDOW))
        seen = self._db.last_scores(child_id)

        candidates = [row for row in pool if row["subject"] == subject and row["id"] not in recent]
        if not candidates:  # a tiny bank: allow repeats rather than ask nothing
            candidates = [row for row in pool if row["subject"] == subject]

        weights = [self._weight(row, rating, seen.get(row["id"])) for row in candidates]
        row = self._rng.choices(candidates, weights=weights, k=1)[0]
        return _to_question(row)

    @staticmethod
    def _weight(row, rating: float, last: tuple[float, int] | None) -> float:
        distance = abs(elo.difficulty_for_level(row["level"]) - rating)
        weight = math.exp(-distance / SPREAD)  # nearest to the child's level is the most likely
        if last is not None and last[0] == 0.0 and last[1] >= RETRY_AFTER:
            weight *= RETRY_BOOST  # spaced repetition: time to try the failed one again
        return weight

    def get(self, question_id: int) -> Question:
        for row in self._db.questions(include_off=True):  # a question turned off mid-game can still be finished
            if row["id"] == question_id:
                return _to_question(row)
        raise LookupError(question_id)


def _to_question(row) -> Question:
    return Question(
        id=row["id"],
        subject=row["subject"],
        level=row["level"],
        kind=row["kind"],
        text=row["text"],
        answers=tuple(json.loads(row["answers"])),
        hint=row["hint"],
        explanation=row["explanation"],
    )
