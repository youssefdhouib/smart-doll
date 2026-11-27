"""Elo-style mastery rating: the child's level per subject, compared with the question's difficulty.

A child rated like the question has a 50 % chance of getting it right. A right answer to a hard
question raises the rating a lot, a wrong answer to an easy one lowers it a lot. Questions are then
chosen close to the rating, so they stay challenging but not frustrating.
"""

from __future__ import annotations

INITIAL_RATING = 1000.0
_BASE = 700.0
_PER_LEVEL = 150.0  # question levels 1..5 -> difficulty 850..1450


def difficulty_for_level(level: int) -> float:
    return _BASE + _PER_LEVEL * level


def expected_score(rating: float, difficulty: float) -> float:
    """Probability (0..1) that a child with this rating answers a question of this difficulty."""
    return 1.0 / (1.0 + 10.0 ** ((difficulty - rating) / 400.0))


def k_factor(attempts: int) -> float:
    """Learn fast while the rating is still a guess, then settle."""
    return 40.0 if attempts < 10 else 24.0


def update(rating: float, difficulty: float, score: float, attempts: int) -> float:
    """New rating after one question. score: 1 = right first time, 0.5 = right with a hint, 0 = wrong."""
    return rating + k_factor(attempts) * (score - expected_score(rating, difficulty))
