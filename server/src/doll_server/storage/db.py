"""Database access. The rest of the code never writes SQL: it calls these functions.

SQLite, one connection shared between the server's worker threads and guarded by a lock.
Privacy: only results are stored (which question, right or wrong, the new level), never audio. What the child
said is stored only when it raised an alert, and deleted after ALERT_KEEP_DAYS days.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from ..tutor.elo import INITIAL_RATING

SCHEMA = Path(__file__).with_name("schema.sql")
ALERT_KEEP_DAYS = 30  # an alert keeps the child's sentence: deleted after this many days
MAX_ALERT_TEXT = 500  # characters kept of the child's sentence and of the doll's answer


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
        self._add_missing_columns()

    def _add_missing_columns(self) -> None:
        """A database made by an older version gets the newer columns (CREATE TABLE IF NOT EXISTS does not add them)."""
        have = {r["name"] for r in self._conn.execute("PRAGMA table_info(alerts)")}
        with self._conn:
            for column in ("said", "reply"):
                if column not in have:
                    self._conn.execute(f"ALTER TABLE alerts ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")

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

    def update_seeded_questions(self, items: list[dict[str, Any]]) -> int:
        """Bring questions already in the bank (same text) up to date with the starter file: a fixed answer,
        hint or explanation reaches an existing database too. Returns how many rows changed."""
        changed = 0
        with self._transaction() as conn:
            for q in items:
                cursor = conn.execute(
                    "UPDATE questions SET subject = ?, level = ?, kind = ?, answers = ?, hint = ?, explanation = ? "
                    "WHERE text = ? AND (subject, level, kind, answers, hint, explanation) IS NOT (?, ?, ?, ?, ?, ?)",
                    (q["subject"], q["level"], q["kind"], json.dumps(q["answers"]), q["hint"], q["explanation"],
                     q["text"],
                     q["subject"], q["level"], q["kind"], json.dumps(q["answers"]), q["hint"], q["explanation"]),
                )  # fmt: skip
                changed += cursor.rowcount
        return changed

    def seed_from_file(self, path: Path) -> tuple[int, int]:
        """Add the starter questions that are missing and update the ones that changed. (added, updated)"""
        items = json.loads(path.read_text(encoding="utf-8"))["questions"]
        return self.seed_questions(items), self.update_seeded_questions(items)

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

    def record_alert(self, child_id: int, kind: str, said: str = "", reply: str = "") -> int:
        """Note that something worrying came up, with the child's sentence and the doll's answer (for the parent).
        Returns the alert's id (its recording, if any, is saved under that id)."""
        now = datetime.now(UTC)
        with self._transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO alerts (child_id, at, kind, said, reply) VALUES (?, ?, ?, ?, ?)",
                (child_id, now.isoformat(timespec="seconds"), kind, said[:MAX_ALERT_TEXT], reply[:MAX_ALERT_TEXT]),
            )
            _forget_old_alerts(conn, now)
            return int(cursor.lastrowid)

    def alert_ids(self) -> set[int]:
        """The ids of every alert still kept (any child): a recording without one of these is deleted."""
        with self._lock:
            return {r["id"] for r in self._conn.execute("SELECT id FROM alerts")}

    def alerts(self, child_id: int, limit: int = 50) -> list[dict[str, Any]]:
        """The alerts of the last 30 days, newest first: [{"id", "at", "kind", "said", "reply"}]."""
        with self._transaction() as conn:
            _forget_old_alerts(conn, datetime.now(UTC))
            rows = conn.execute(
                "SELECT id, at, kind, said, reply FROM alerts WHERE child_id = ? ORDER BY id DESC LIMIT ?", (child_id, limit)
            ).fetchall()
        return [dict(r) for r in rows]

    def delete_alert(self, child_id: int, alert_id: int) -> bool:
        with self._transaction() as conn:
            return conn.execute("DELETE FROM alerts WHERE id = ? AND child_id = ?", (alert_id, child_id)).rowcount > 0

    def delete_alerts(self, child_id: int) -> int:
        with self._transaction() as conn:
            return conn.execute("DELETE FROM alerts WHERE child_id = ?", (child_id,)).rowcount

    # ---- the parent's settings ------------------------------------------------------------

    def get_settings(self, child_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT json FROM settings WHERE child_id = ?", (child_id,)).fetchone()
        return json.loads(row["json"]) if row else None

    def set_settings(self, child_id: int, settings: dict[str, Any]) -> None:
        with self._transaction() as conn:
            conn.execute(
                "INSERT INTO settings (child_id, json) VALUES (?, ?) "
                "ON CONFLICT (child_id) DO UPDATE SET json = excluded.json",
                (child_id, json.dumps(settings)),
            )

    # ---- sessions: how long the child played -----------------------------------------------

    # ---- paired phones -------------------------------------------------------------------------

    def add_device(self, name: str, token_hash: str) -> int:
        now = datetime.now(UTC).isoformat()
        with self._transaction() as conn:
            return conn.execute(
                "INSERT INTO parent_devices (name, token_hash, created_at, last_seen_at) VALUES (?, ?, ?, ?)", (name, token_hash, now, now)
            ).lastrowid

    def touch_device(self, token_hash: str) -> bool:
        with self._transaction() as conn:
            cursor = conn.execute("UPDATE parent_devices SET last_seen_at = ? WHERE token_hash = ?", (datetime.now(UTC).isoformat(), token_hash))
            return cursor.rowcount > 0

    def devices(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT id, name, created_at, last_seen_at FROM parent_devices ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def revoke_device(self, device_id: int) -> bool:
        with self._transaction() as conn:
            return conn.execute("DELETE FROM parent_devices WHERE id = ?", (device_id,)).rowcount > 0

    def start_session(self, child_id: int) -> int:
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO sessions (child_id, started_at, last_seen_at) VALUES (?, ?, ?)", (child_id, now, now)
            )
            return int(cursor.lastrowid)

    def touch_session(self, session_id: int, questions: int = 0) -> None:
        """The child is still there (and finished `questions` more questions)."""
        with self._transaction() as conn:
            conn.execute(
                "UPDATE sessions SET last_seen_at = ?, questions = questions + ? WHERE id = ?",
                (datetime.now(UTC).isoformat(timespec="seconds"), questions, session_id),
            )

    def sessions_per_day(self, child_id: int, days: int = 7) -> list[dict[str, Any]]:
        """Minutes and questions per local day, oldest first, for the last `days` days (empty days = 0)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT started_at, last_seen_at, questions FROM sessions WHERE child_id = ?", (child_id,)
            ).fetchall()
        today = _local_day(datetime.now(UTC).isoformat())
        per_day: dict[date, list[float]] = {today - timedelta(days=n): [0.0, 0] for n in range(days)}
        for row in rows:
            day = _local_day(row["started_at"])
            if day in per_day:
                minutes = (datetime.fromisoformat(row["last_seen_at"]) - datetime.fromisoformat(row["started_at"])).total_seconds() / 60
                per_day[day][0] += minutes
                per_day[day][1] += row["questions"]
        return [{"day": d.isoformat(), "minutes": round(v[0], 1), "questions": int(v[1])} for d, v in sorted(per_day.items())]

    def minutes_today(self, child_id: int) -> float:
        return self.sessions_per_day(child_id, 1)[-1]["minutes"]

    def daily_results(self, child_id: int, days: int = 14) -> list[dict[str, Any]]:
        """Per local day: questions answered and the share answered right, oldest first (days without play are left out)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT asked_at, score FROM attempts WHERE child_id = ? ORDER BY id", (child_id,)
            ).fetchall()
        first = _local_day(datetime.now(UTC).isoformat()) - timedelta(days=days - 1)
        totals: dict[date, list[float]] = {}
        for row in rows:
            day = _local_day(row["asked_at"])
            if day >= first:
                totals.setdefault(day, []).append(row["score"])
        return [
            {"day": d.isoformat(), "answered": len(s), "average": round(sum(s) / len(s), 2)} for d, s in sorted(totals.items())
        ]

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


def _forget_old_alerts(conn: sqlite3.Connection, now: datetime) -> None:
    """Alerts (with the child's words) are kept ALERT_KEEP_DAYS days, then deleted."""
    cutoff = (now - timedelta(days=ALERT_KEEP_DAYS)).isoformat(timespec="seconds")
    conn.execute("DELETE FROM alerts WHERE at < ?", (cutoff,))


def _local_day(iso: str) -> date:
    """The day (in the computer's time zone) of a stored UTC timestamp: what a parent calls "today"."""
    return datetime.fromisoformat(iso).astimezone().date()
