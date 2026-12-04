"""What the parent app can ask the server. Plain functions: no web code in here.

The HTTP adapter (api/parent.py) exposes them today; a BLE adapter can expose the very same functions later.
Everything returned is plain data (dicts and lists) so it can be sent as JSON as it is.
Privacy: results, time and alerts. What the child said appears only in an alert (kept 30 days, the parent can delete it).
"""

from __future__ import annotations

import json
from typing import Any

from ..doll_status import DollStatus
from ..storage.db import Database
from ..storage.recordings import AlertRecordings
from ..tutor.elo import INITIAL_RATING, difficulty_for_level
from ..tutor.guardrails import ALERT_KINDS
from ..tutor.validation import SUBJECTS, clean_question, validate_question

MIN_LIMIT_MINUTES = 5
MAX_LIMIT_MINUTES = 480
MAX_WEIGHT = 1000

# What a parent reads (the doll has already told the child to talk to a grown-up).
ALERT_MESSAGES = {
    "serious": "Said something about being hurt, or about hurting themselves. Please talk with them.",
    "stranger": "Mentioned a stranger, or someone asking them to go with them.",
    "bullying": "Said other children are mean to them, hurt them or leave them out.",
    "feeling": "Said they feel scared, sad or alone.",
    "isolation": "Asked the doll to be their only friend, or not to talk to anyone else.",
    "secret": "Asked the doll to keep a secret from you.",
}
assert set(ALERT_MESSAGES) == ALERT_KINDS


class ValidationError(ValueError):
    """Something the parent sent is not acceptable; `problems` says what, in plain sentences."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


class ParentService:
    def __init__(
        self, db: Database, child_name: str = "child", doll: DollStatus | None = None, recordings: AlertRecordings | None = None
    ) -> None:
        self._db = db
        self._recordings = recordings
        self._doll = doll or DollStatus()
        self._name = child_name
        self._child = db.child_id(child_name)

    # ---- what the parent reads ------------------------------------------------------------

    def overview(self) -> dict[str, Any]:
        """The first screen: today, each subject, and whether anything worrying came up this week."""
        settings = self.settings()
        today = self._db.sessions_per_day(self._child, 1)[-1]
        recent = self.alerts(limit=200)
        return {
            "child": self._name,
            "doll": self._doll.snapshot(),
            "today": {
                "minutes": today["minutes"],
                "questions": today["questions"],
                "limit_minutes": settings["daily_limit_minutes"],
            },
            "subjects": self._subjects(),
            "alerts": {"count": len(recent), "latest": recent[0] if recent else None},
        }

    def progress(self, days: int = 14) -> dict[str, Any]:
        days = _clamp(days, 1, 90)
        return {
            "subjects": self._subjects(),
            "daily_results": self._db.daily_results(self._child, days),
            "time_per_day": self._db.sessions_per_day(self._child, days),
        }

    def sessions(self, days: int = 7) -> list[dict[str, Any]]:
        return self._db.sessions_per_day(self._child, _clamp(days, 1, 90))

    def alerts(self, limit: int = 50) -> list[dict[str, Any]]:
        """The last 30 days: kind, time, a message for the parent, the child's sentence and the doll's answer."""
        rows = self._db.alerts(self._child, _clamp(limit, 1, 500))  # also forgets alerts older than 30 days
        if self._recordings is not None:
            self._recordings.keep_only(self._db.alert_ids())  # ...and their recordings
        return [
            {**row, "message": ALERT_MESSAGES.get(row["kind"], "Something worrying came up."), "has_audio": self._has_audio(row["id"])}
            for row in rows
        ]

    def _has_audio(self, alert_id: int) -> bool:
        return self._recordings is not None and self._recordings.has(alert_id)

    def alert_audio(self, alert_id: int) -> bytes | None:
        """The child's voice for one of this child's alerts (WAV), or None."""
        if self._recordings is None or alert_id not in {a["id"] for a in self._db.alerts(self._child, 500)}:
            return None
        return self._recordings.load(alert_id)

    def delete_alert(self, alert_id: int) -> bool:
        deleted = self._db.delete_alert(self._child, alert_id)
        if deleted and self._recordings is not None:
            self._recordings.delete(alert_id)
        return deleted

    def delete_alerts(self) -> int:
        deleted = self._db.delete_alerts(self._child)
        if self._recordings is not None:
            self._recordings.keep_only(self._db.alert_ids())
        return deleted

    def _subjects(self) -> list[dict[str, Any]]:
        """Level, questions finished and average score per subject; a subject not played yet shows the starting level."""
        by_subject = {row["subject"]: row for row in self._db.summary(self._child)}
        result = []
        for subject in SUBJECTS:
            row = by_subject.get(subject)
            rating = row["rating"] if row else round(INITIAL_RATING)
            result.append(
                {
                    "subject": subject,
                    "level": _level_for(rating),
                    "rating": rating,
                    "answered": row["answered"] if row else 0,
                    "average_score": row["average"] if row else None,  # 1 = right first time, 0.5 = with a hint, 0 = wrong
                }
            )
        return result

    # ---- settings -------------------------------------------------------------------------

    def settings(self) -> dict[str, Any]:
        """What the doll uses now: the parent's choices, with the defaults filled in."""
        saved = self._db.get_settings(self._child) or {}
        return {
            "subjects": saved.get("subjects") or list(SUBJECTS),
            "weights": {s: float((saved.get("weights") or {}).get(s, 1.0)) for s in SUBJECTS},
            "daily_limit_minutes": saved.get("daily_limit_minutes"),
        }

    def update_settings(self, changes: dict[str, Any]) -> dict[str, Any]:
        """Change only what is given: subjects, weights, daily_limit_minutes (None = no limit)."""
        new = self.settings() | {k: v for k, v in changes.items() if k in ("subjects", "weights", "daily_limit_minutes")}
        problems = _settings_problems(new)
        if problems:
            raise ValidationError(problems)
        self._db.set_settings(self._child, new)
        return self.settings()

    # ---- the question bank ------------------------------------------------------------------

    def questions(self, subject: str | None = None) -> list[dict[str, Any]]:
        rows = self._db.questions([subject] if subject else None)
        return [
            {
                "id": r["id"], "subject": r["subject"], "level": r["level"], "kind": r["kind"], "text": r["text"],
                "answers": json.loads(r["answers"]), "hint": r["hint"], "explanation": r["explanation"],
            }
            for r in rows
        ]  # fmt: skip

    def add_question(self, data: dict[str, Any]) -> dict[str, Any]:
        """Add a question after the quality gate (the same rules as the starter bank)."""
        question = clean_question(data)
        existing = [row["text"] for row in self._db.questions()]
        problems = validate_question(question, existing)
        if problems:
            raise ValidationError(problems)
        self._db.seed_questions([question])
        return next(q for q in self.questions(question["subject"]) if q["text"] == question["text"])


def _level_for(rating: float) -> int:
    """The question level (1 to 5) that matches a rating best."""
    return min(range(1, 6), key=lambda level: abs(difficulty_for_level(level) - rating))


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def _settings_problems(s: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    subjects = s["subjects"]
    if not isinstance(subjects, list) or not subjects:
        problems.append("choose at least one subject")
    elif not all(x in SUBJECTS for x in subjects) or len(set(subjects)) != len(subjects):
        problems.append(f"subjects must be some of: {', '.join(SUBJECTS)} (no repeats)")
    weights = s["weights"]
    if not isinstance(weights, dict) or not all(
        k in SUBJECTS and isinstance(v, int | float) and not isinstance(v, bool) and 0 <= v <= MAX_WEIGHT
        for k, v in weights.items()
    ):
        problems.append(f"weights must be numbers from 0 to {MAX_WEIGHT}, one per subject")
    elif problems == [] and not any(weights.get(x, 0) > 0 for x in subjects):
        problems.append("at least one chosen subject needs a weight above 0")
    limit = s["daily_limit_minutes"]
    if limit is not None and (
        not isinstance(limit, int) or isinstance(limit, bool) or not MIN_LIMIT_MINUTES <= limit <= MAX_LIMIT_MINUTES
    ):
        problems.append(f"the daily limit must be a whole number of minutes from {MIN_LIMIT_MINUTES} to {MAX_LIMIT_MINUTES}, or empty for no limit")
    return problems
