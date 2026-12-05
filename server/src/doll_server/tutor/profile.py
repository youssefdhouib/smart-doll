"""The child's profile, set by the parent in the app: first name, how the doll says it, and age.

It is saved with the parent's other settings (the "profile" key of the settings JSON) and read each time it is
needed, so a change in the app applies to the doll's very next sentence. The database key of the child
(TUTOR_CHILD) never changes: the results stay attached to the same child when the name shown changes.
"""

from __future__ import annotations

import re
from typing import Any

from ..storage.db import Database
from .elo import INITIAL_RATING, difficulty_for_level

MIN_AGE, MAX_AGE = 4, 12
MAX_NAME = 30
MAX_SAY = 40
_NAME = re.compile(r"^[^\W\d_]+(?:[ '\-][^\W\d_]+)*$")  # letters, one space, hyphen or apostrophe between parts


def read_profile(db: Database, child_id: int, default_name: str | None, default_say: str = "") -> dict[str, Any]:
    """{"name", "say", "age"}: what the parent saved, else the .env values (TUTOR_CHILD, TUTOR_CHILD_SAY)."""
    saved = (db.get_settings(child_id) or {}).get("profile") or {}
    if "name" in saved:  # the parent set the profile: their values, even an empty pronunciation
        return {"name": saved.get("name") or None, "say": saved.get("say") or "", "age": saved.get("age")}
    return {"name": default_name or None, "say": default_say if default_name else "", "age": None}


def start_level(age: int | None) -> int:
    """The question level (1 to 5) a child of this age starts at; the level then follows the answers.
    No age: level 2, the usual start (INITIAL_RATING)."""
    if age is None:
        return 2
    if age <= 6:
        return 1
    return 2 if age <= 8 else 3


def start_rating(age: int | None) -> float:
    return INITIAL_RATING if age is None else float(difficulty_for_level(start_level(age)))


def profile_problems(p: dict[str, Any]) -> list[str]:
    problems = []
    name, say, age = p.get("name"), p.get("say"), p.get("age")
    if not isinstance(name, str) or not name.strip():
        problems.append("type the child's first name")
    elif len(name.strip()) > MAX_NAME or not _NAME.match(name.strip()):
        problems.append(f"the first name can only have letters (at most {MAX_NAME}), like Doudi or Anne-Marie")
    if say is not None and (not isinstance(say, str) or len(say.strip()) > MAX_SAY or (say.strip() and not _NAME.match(say.strip()))):
        problems.append(f"the pronunciation can only have letters (at most {MAX_SAY}), like Doodee")
    if age is not None and (not isinstance(age, int) or isinstance(age, bool) or not MIN_AGE <= age <= MAX_AGE):
        problems.append(f"the age must be a whole number from {MIN_AGE} to {MAX_AGE}, or empty")
    return problems
