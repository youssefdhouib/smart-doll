"""Database access. The rest of the code never writes SQL: it calls these functions.

SQLite, one connection shared between the server's worker threads and guarded by a lock.
Privacy: only results are stored (which question, right or wrong, the new level), never audio or
what the child said.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..tutor.elo import INITIAL_RATING

SCHEMA = Path(__file__).with_name("schema.sql")


class Database:
    def __init__(self, path: Path | str = ":memory:") -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        if str(path) != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")  # a parent app can read while the doll writes
        self._lock = threading.Lock()
        self._conn.executescript(SCHEMA.read_text(encoding="utf-8"))

    def close(self) -> None:
        self._conn.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock, self._conn:  # commits on success, rolls back on error
            yield self._conn

    # ---- questions ------------------------------------------------------------------------

    def seed_questions(self, items: list[dict[str, Any]]) -> int:
        """Add the questions that are not in the bank yet (matched by their text). Returns how many."""
        added = 0
        with self._transaction() as conn:
            for q in items:
                cursor = conn.execute(
                    "INSERT OR IGNORE INTO questions (subject, level, kind, text, answers, hint, explanation) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (q["subject"], q["level"], q["kind"], q["text"], json.dumps(q["answers"]), q["hint"], q["explanation"]),
                )
                added += cursor.rowcount
        return added

    def seed_from_file(self, path: Path) -> int:
        return self.seed_questions(json.loads(path.read_text(encoding="utf-8"))["questions"])

    def questions(self, subjects: list[str] | None = None) -> list[sqlite3.Row]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM questions ORDER BY id").fetchall()
        return [r for r in rows if subjects is None or r["subject"] in subjects]

    # ---- children and levels --------------------------------------------------------------

    def child_id(self, name: str) -> int:
        with self._transaction() as conn:
            conn.execute("INSERT OR IGNORE INTO children (name) VALUES (?)", (name,))
            return conn.execute("SELECT id FROM children WHERE name = ?", (name,)).fetchone()["id"]

    def rating(self, child_id: int, subject: str) -> tuple[float, int]:
        """(rating, number of finished questions) of the child in a subject."""
        with self._lock:
            row = self._conn.execute(
                "SELECT rating, attempts FROM ratings WHERE child_id = ? AND subject = ?", (child_id, subject)
            ).fetchone()
        return (row["rating"], row["attempts"]) if row else (INITIAL_RATING, 0)

    def record_attempt(
        self, child_id: int, question_id: int, subject: str, score: float, tries: int, new_rating: float
    ) -> None:
        """Save one finished question and the child's new level, together or not at all."""
        with self._transaction() as conn:
            conn.execute(
                "INSERT INTO attempts (child_id, question_id, asked_at, score, tries, rating_after) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (child_id, question_id, datetime.now(UTC).isoformat(timespec="seconds"), score, tries, new_rating),
            )
            conn.execute(
                "INSERT INTO ratings (child_id, subject, rating, attempts) VALUES (?, ?, ?, 1) "
                "ON CONFLICT (child_id, subject) DO UPDATE SET rating = excluded.rating, attempts = attempts + 1",
                (child_id, subject, new_rating),
            )

    def recent_question_ids(self, child_id: int, count: int) -> list[int]:
        """The last questions this child finished, newest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT question_id FROM attempts WHERE child_id = ? ORDER BY id DESC LIMIT ?", (child_id, count)
            ).fetchall()
        return [r["question_id"] for r in rows]

    def last_scores(self, child_id: int) -> dict[int, tuple[float, int]]:
        """For each question the child has seen: (score of the last time, how many questions ago)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT question_id, score FROM attempts WHERE child_id = ? ORDER BY id DESC", (child_id,)
            ).fetchall()
        seen: dict[int, tuple[float, int]] = {}
        for age, row in enumerate(rows):
            seen.setdefault(row["question_id"], (row["score"], age))
        return seen

    def record_alert(self, child_id: int, kind: str) -> None:
        """Note that a worrying category came up (for the parent). Never stores what was said."""
        with self._transaction() as conn:
            conn.execute(
                "INSERT INTO alerts (child_id, at, kind) VALUES (?, ?, ?)",
                (child_id, datetime.now(UTC).isoformat(timespec="seconds"), kind),
            )

    def alerts(self, child_id: int, limit: int = 50) -> list[dict[str, str]]:
        """The latest alerts, newest first: [{"at": ..., "kind": ...}]."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT at, kind FROM alerts WHERE child_id = ? ORDER BY id DESC LIMIT ?", (child_id, limit)
            ).fetchall()
        return [{"at": r["at"], "kind": r["kind"]} for r in rows]

    def summary(self, child_id: int) -> list[dict[str, Any]]:
        """Per subject: level, questions finished and the share answered right (for the parent app)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT q.subject AS subject, COUNT(*) AS answered, AVG(a.score) AS average "
                "FROM attempts a JOIN questions q ON q.id = a.question_id WHERE a.child_id = ? GROUP BY q.subject",
                (child_id,),
            ).fetchall()
        result = []
        for row in rows:
            rating, _ = self.rating(child_id, row["subject"])
            result.append(
                {"subject": row["subject"], "answered": row["answered"], "average": round(row["average"], 2), "rating": round(rating)}
            )
        return result
