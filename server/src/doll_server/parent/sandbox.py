""""Try the doll": the parent types a sentence and sees (and can hear) what the doll would answer.

It runs the very same lesson and talk code as the doll, with the same language model, worry check and safety
filter, but on a throw-away copy of the question bank, settings and levels kept in memory. Nothing is written
to the real database: no result, no time played, no alert reaches the parent, and nothing is kept after the
server stops. Only one try conversation exists at a time (a parent testing, not a second child).
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterable
from typing import Any

from ..core.interfaces import Responder
from ..storage.db import Database
from ..tutor.validation import SUBJECTS

MAX_CHARS = 200


class TryTheDoll:
    def __init__(
        self,
        real_db: Database,
        child_key: str,
        make_responder: Callable[[Database], Responder],
        sentence_filter: Callable[[str], str] = lambda s: s,
    ) -> None:
        self._real = real_db
        self._child_key = child_key
        self._make = make_responder
        self._filter = sentence_filter
        self._lock = threading.Lock()
        self._db: Database | None = None
        self._responder: Responder | None = None

    def start(self) -> dict[str, Any]:
        """A new try conversation, like waking the doll up: its greeting."""
        with self._lock:
            self._db = self._copy()
            self._responder = self._make(self._db)
            self._responder.reset()
            return self._answer(self._responder.opening())

    def say(self, text: str) -> dict[str, Any]:
        """What the doll answers to the parent's sentence (a conversation is started if needed)."""
        text = " ".join(str(text).split())[:MAX_CHARS]
        if not text:
            raise ValueError("type something the child could say")
        if self._responder is None:
            self.start()
        with self._lock:
            assert self._responder is not None
            return self._answer(self._responder.reply(text))

    def _answer(self, pieces: Iterable[str]) -> dict[str, Any]:
        assert self._responder is not None and self._db is not None
        replies = [self._filter(p) for p in pieces if p and p.strip()]
        take = getattr(self._responder, "take_alert_id", None)
        alert_id = take() if take else None
        kind = None
        if alert_id is not None:
            child = self._db.child_id(self._child_key)
            kind = next((a["kind"] for a in self._db.alerts(child, 50) if a["id"] == alert_id), None)
        return {
            "replies": replies,
            "mode": getattr(self._responder, "mode", "game"),
            "alert": kind,  # the kind of alert this sentence WOULD send (none is sent from here)
            "asleep": bool(getattr(self._responder, "said_goodbye", False)),
        }

    def _copy(self) -> Database:
        """An in-memory database with the real questions (turned-on ones), settings and levels."""
        db = Database(":memory:")
        rows = self._real.questions()
        items = [
            {k: r[k] for k in ("subject", "level", "kind", "text", "hint", "explanation")} | {"answers": _answers(r["answers"])}
            for r in rows
        ]
        db.seed_questions(items)
        real_child = self._real.child_id(self._child_key)
        child = db.child_id(self._child_key)
        saved = dict(self._real.get_settings(real_child) or {})
        saved.pop("daily_limit_minutes", None)  # the daily limit must not stop the parent's test
        db.set_settings(child, saved)
        for subject in SUBJECTS:
            rating, _ = self._real.rating(real_child, subject)
            db.set_rating(child, subject, rating)
        return db


def _answers(raw: str) -> list[str]:
    return json.loads(raw)
