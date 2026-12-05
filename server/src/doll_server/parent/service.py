"""What the parent app can ask the server. Plain functions: no web code in here.

The HTTP adapter (api/parent.py) exposes them today; a BLE adapter can expose the very same functions later.
Everything returned is plain data (dicts and lists) so it can be sent as JSON as it is.
Privacy: results, time and alerts. What the child said appears only in an alert (kept 30 days, the parent can delete it).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from ..core.audio import pcm16_to_wav
from ..doll_status import DollStatus
from ..storage.db import Database
from ..storage.recordings import AlertRecordings
from ..tutor import companion as talk
from ..tutor import session as lesson
from ..tutor.elo import difficulty_for_level
from ..tutor.guardrails import ALERT_KINDS, guard_for
from ..tutor.profile import profile_problems, read_profile, start_rating
from ..tutor.session import spoken_name
from ..tutor.validation import SUBJECTS, clean_question, validate_question
from .sandbox import TryTheDoll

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

# What a parent can do about it: short, calm, practical (not a diagnosis). Shown under each alert.
ALERT_ADVICE = {
    "serious": "Talk with them today, calmly and alone. Listen first, thank them for telling, and do not get angry. "
    "If they may be hurt or in danger, contact your doctor or the local child helpline.",
    "stranger": "Ask gently who it was and what happened. Remind them: never go with someone they do not know, "
    "and always tell you. If someone really approached them, tell the school or the police.",
    "bullying": "Ask what happened and who was there, without blaming. Tell them it is not their fault. "
    "If it goes on, talk with their teacher.",
    "feeling": "Find a quiet moment to ask how they feel and listen. Name the feeling with them. "
    "If it lasts for days, talk with their doctor or teacher.",
    "isolation": "Make time to play together and with friends. Remind them the doll is a toy, and the people "
    "who love them are the ones to talk to.",
    "secret": "Explain the difference: a surprise is fun and ends soon, a secret that feels bad must be told. "
    "Ask, calmly, whether someone asked them to keep a secret.",
}
assert set(ALERT_ADVICE) == ALERT_KINDS
SAY_MAX_CHARS = 300  # "hear it": one or two sentences, not a book
WEEK = 7


class ValidationError(ValueError):
    """Something the parent sent is not acceptable; `problems` says what, in plain sentences."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


class ParentService:
    def __init__(
        self,
        db: Database,
        child_name: str = "child",
        doll: DollStatus | None = None,
        recordings: AlertRecordings | None = None,
        default_say: str = "",
        voice: Callable[[str], tuple[bytes, int]] | None = None,
        sandbox: TryTheDoll | None = None,
    ) -> None:
        """child_name: the database key of the child (TUTOR_CHILD); the name shown and said comes from the profile.
        voice: text -> (16-bit PCM, sample rate), the doll's voice, for "hear it". sandbox: "Try the doll"."""
        self._db = db
        self._recordings = recordings
        self._doll = doll or DollStatus()
        self._name = child_name
        self._default_say = default_say
        self._child = db.child_id(child_name)
        self._voice = voice
        self._sandbox = sandbox

    # ---- what the parent reads ------------------------------------------------------------

    def overview(self) -> dict[str, Any]:
        """The first screen: today, each subject, and whether anything worrying came up this week."""
        settings = self.settings()
        today = self._db.sessions_per_day(self._child, 1)[-1]
        recent = self.alerts(limit=200)
        profile = self.profile()
        return {
            "child": profile["name"] or self._name,
            "profile": profile,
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
            {
                **row,
                "message": ALERT_MESSAGES.get(row["kind"], "Something worrying came up."),
                "advice": ALERT_ADVICE.get(row["kind"], "Talk with them calmly and listen."),
                "has_audio": self._has_audio(row["id"]),
            }
            for row in rows
        ]

    def mark_talked_about(self, alert_id: int, done: bool = True) -> bool:
        """The parent talked with the child about this alert (or takes it back)."""
        return self._db.mark_alert_talked_about(self._child, alert_id, done)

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
        """Per subject: level, questions finished, right first time / with a hint / not yet, and this week
        against the week before (average score, None = not played that week)."""
        by_subject = {row["subject"]: row for row in self._db.summary(self._child)}
        now = datetime.now(UTC)
        recent = self._db.attempts_since(self._child, (now - timedelta(days=2 * WEEK)).isoformat(timespec="seconds"))
        split = (now - timedelta(days=WEEK)).isoformat(timespec="seconds")
        result = []
        for subject in SUBJECTS:
            row = by_subject.get(subject)
            rating = round(self._db.rating(self._child, subject)[0])  # a reset or the start level for the age shows too
            this_week = [a["score"] for a in recent if a["subject"] == subject and a["asked_at"] >= split]
            last_week = [a["score"] for a in recent if a["subject"] == subject and a["asked_at"] < split]
            result.append(
                {
                    "subject": subject,
                    "level": _level_for(rating),
                    "rating": rating,
                    "answered": row["answered"] if row else 0,
                    "average_score": row["average"] if row else None,  # 1 = right first time, 0.5 = with a hint, 0 = wrong
                    "right_first": row["right_first"] if row else 0,
                    "with_hint": row["with_hint"] if row else 0,
                    "not_yet": row["not_yet"] if row else 0,
                    "week": {
                        "answered": len(this_week),
                        "average": _mean(this_week),
                        "previous_answered": len(last_week),
                        "previous_average": _mean(last_week),
                    },
                }
            )
        return result

    def results(self, subject: str | None = None) -> dict[str, Any]:
        """Every question the child finished (right first time / with a hint / not yet, and the right answer),
        newest first, and the ones that need practice. Never what the child said."""
        if subject is not None and subject not in SUBJECTS:
            raise ValidationError([f"subject must be one of: {', '.join(SUBJECTS)}"])
        rows = [
            {**r, "answer": r["answers"][0] if r["answers"] else ""}
            for r in self._db.question_results(self._child)
            if subject is None or r["subject"] == subject
        ]
        for r in rows:
            del r["answers"]
        practice = sorted((r for r in rows if r["last_score"] < 1), key=lambda r: (r["average"], -r["asked"]))[:5]
        return {"questions": rows, "needs_practice": practice}

    def timeline(self, limit: int = 30) -> list[dict[str, Any]]:
        """The last wake-ups, newest first: when, how long, and how the questions went."""
        return self._db.session_list(self._child, _clamp(limit, 1, 200))

    def weekly(self) -> dict[str, Any]:
        """The last 7 days in a few numbers, against the 7 days before."""
        now = datetime.now(UTC)
        split = (now - timedelta(days=WEEK)).isoformat(timespec="seconds")
        recent = self._db.attempts_since(self._child, (now - timedelta(days=2 * WEEK)).isoformat(timespec="seconds"))
        this_week = [a for a in recent if a["asked_at"] >= split]
        last_week = [a for a in recent if a["asked_at"] < split]
        days = self._db.sessions_per_day(self._child, 2 * WEEK)
        per_subject = []
        for subject in SUBJECTS:
            scores = [a["score"] for a in this_week if a["subject"] == subject]
            per_subject.append({"subject": subject, "answered": len(scores), "average": _mean(scores)})
        played = [s for s in per_subject if s["answered"]]
        best = max(played, key=lambda s: (s["average"], s["answered"]))["subject"] if played else None
        hardest = min(played, key=lambda s: (s["average"], -s["answered"]))["subject"] if len(played) > 1 else None
        alerts = [a for a in self._db.alerts(self._child, 500) if a["at"] >= split]
        scores = [a["score"] for a in this_week]
        return {
            "days_played": sum(1 for d in days[-WEEK:] if d["minutes"] > 0 or d["questions"] > 0),
            "minutes": round(sum(d["minutes"] for d in days[-WEEK:]), 1),
            "previous_minutes": round(sum(d["minutes"] for d in days[:-WEEK]), 1),
            "answered": len(scores),
            "previous_answered": len(last_week),
            "right_first": scores.count(1.0),
            "with_hint": scores.count(0.5),
            "not_yet": scores.count(0.0),
            "average": _mean(scores),
            "previous_average": _mean([a["score"] for a in last_week]),
            "subjects": per_subject,
            "best_subject": best,
            "practice_subject": hardest if hardest != best else None,
            "alerts": len(alerts),
            "alerts_not_talked_about": sum(1 for a in alerts if not a.get("talked_about_at")),
        }

    def phrases(self) -> list[dict[str, Any]]:
        """What the doll really says: its fixed sentences, grouped. (In talk, the language model also makes up
        short answers; each one passes the same safety filter.)"""
        name = self.profile()["name"]
        welcomes = [g.format(name=name) for g in talk.NAMED_WELCOMES] if name else list(talk.WELCOMES)
        praise = lesson._TEMPLATES
        return [
            {"group": "Hello", "about": "When the doll wakes up (it changes each time).", "phrases": welcomes},
            {"group": "Right first time", "about": "Sometimes with the child's name at the end.", "phrases": praise["right_first"]},
            {"group": "Right with a hint", "about": "", "phrases": praise["right_hint"]},
            {"group": "Not yet", "about": "Then the doll asks again, or gives a hint. It never makes the child feel bad.",
             "phrases": praise["try_again"] + praise["revealed"]},
            {"group": "The game", "about": "Starting, pausing and moving on.",
             "phrases": [talk.OFFER, talk.START_GAME, lesson.MOVE_ON, lesson.TAKE_YOUR_TIME, lesson.WHEN_READY, talk.BACK_TO_TALK]},
            {"group": "Worries", "about": "When the child says something worrying. You get an alert for these.",
             "phrases": [guard_for(k).reply for k in ("serious", "stranger", "bullying", "feeling", "isolation", "secret")]
             + [lesson.ALERT_PAUSE, talk.TOLD_A_GROWN_UP]},
            {"group": "Safety", "about": "Danger, private details, grown-up topics, unkind words. No alert for these.",
             "phrases": [guard_for(k).reply for k in ("danger", "private", "adult", "kindwords", "recording", "beliefs", "violence")]},
            {"group": "Time and goodbye", "about": "When the daily limit is reached, or the child says bye.",
             "phrases": [talk.TIME_UP, lesson.GOODBYE]},
        ]

    # ---- the child's profile -----------------------------------------------------------------

    def profile(self) -> dict[str, Any]:
        """{"name", "say", "age", "start_level"}: the name shown in the app and said by the doll."""
        p = read_profile(self._db, self._child, spoken_name(self._name), self._default_say)
        return p | {"start_level": _level_for(start_rating(p["age"]))}

    def update_profile(self, changes: dict[str, Any]) -> dict[str, Any]:
        """Change the first name, its pronunciation and the age. A new age sets the starting level of the
        subjects not played yet (a subject already played keeps the level the child reached)."""
        current = self.profile()
        new = {k: current[k] for k in ("name", "say", "age")} | {k: v for k, v in changes.items() if k in ("name", "say", "age")}
        if new.get("say") is None:
            new["say"] = ""
        problems = profile_problems(new)
        if problems:
            raise ValidationError(problems)
        new = {"name": new["name"].strip(), "say": new["say"].strip(), "age": new["age"]}
        saved = self._db.get_settings(self._child) or {}
        self._db.set_settings(self._child, saved | {"profile": new})
        if new["age"] != current["age"]:
            for subject in SUBJECTS:
                if self._db.rating(self._child, subject)[1] == 0:
                    self._db.set_rating(self._child, subject, start_rating(new["age"]))
        return self.profile()

    def pronunciations(self) -> dict[str, str]:
        """{written name: how to say it}, for the doll's voice (Pronounce)."""
        p = self.profile()
        return {p["name"]: p["say"]} if p["name"] and p["say"] else {}

    def speak(self, text: str) -> bytes:
        """The doll's voice saying a short text, as a WAV file (to hear the name, or a Try the doll answer)."""
        text = " ".join(str(text).split())
        if not text or len(text) > SAY_MAX_CHARS:
            raise ValidationError([f"the text must have 1 to {SAY_MAX_CHARS} characters"])
        if self._voice is None:
            raise LookupError("the doll's voice is not loaded on this server")
        pcm, rate = self._voice(text)
        return pcm16_to_wav(pcm, rate)

    # ---- "Try the doll" -----------------------------------------------------------------------

    def try_start(self) -> dict[str, Any]:
        return self._try().start()

    def try_say(self, text: str) -> dict[str, Any]:
        try:
            return self._try().say(text)
        except ValueError as error:
            raise ValidationError([str(error)]) from None

    def _try(self) -> TryTheDoll:
        if self._sandbox is None:
            raise LookupError("Try the doll needs the full server (the language model is not loaded)")
        return self._sandbox

    # ---- settings -------------------------------------------------------------------------

    def settings(self) -> dict[str, Any]:
        """What the doll uses now: the parent's choices, with the defaults filled in. (The profile is apart.)"""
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
        saved = self._db.get_settings(self._child) or {}
        self._db.set_settings(self._child, saved | new)  # keeps the profile saved in the same place
        return self.settings()

    def reset_level(self, subject: str) -> dict[str, Any]:
        """Start a subject again at the level for the child's age (the history of answers stays)."""
        if subject not in SUBJECTS:
            raise ValidationError([f"subject must be one of: {', '.join(SUBJECTS)}"])
        self._db.set_rating(self._child, subject, start_rating(self.profile()["age"]))
        return next(s for s in self._subjects() if s["subject"] == subject)

    # ---- the question bank ------------------------------------------------------------------

    def questions(self, subject: str | None = None) -> list[dict[str, Any]]:
        """The whole bank, turned-off questions included (enabled = false): the parent can turn them back on."""
        rows = self._db.questions([subject] if subject else None, include_off=True)
        return [
            {
                "id": r["id"], "subject": r["subject"], "level": r["level"], "kind": r["kind"], "text": r["text"],
                "answers": json.loads(r["answers"]), "hint": r["hint"], "explanation": r["explanation"],
                "enabled": bool(r["enabled"]), "mine": r["custom"] == 1, "edited": r["custom"] == 2,
            }
            for r in rows
        ]  # fmt: skip

    def _question(self, question_id: int) -> dict[str, Any] | None:
        return next((q for q in self.questions() if q["id"] == question_id), None)

    def edit_question(self, question_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        """Change a question (same quality gate as a new one). None if it does not exist."""
        current = self._question(question_id)
        if current is None:
            return None
        merged = {k: current[k] for k in ("subject", "level", "kind", "text", "answers", "hint", "explanation")}
        question = clean_question(merged | {k: v for k, v in data.items() if k in merged})
        others = [row["text"] for row in self._db.questions(include_off=True) if row["id"] != question_id]
        problems = validate_question(question, others)
        if problems:
            raise ValidationError(problems)
        self._db.update_question(question_id, question)
        return self._question(question_id)

    def set_question_enabled(self, question_id: int, enabled: bool) -> dict[str, Any] | None:
        if not self._db.set_question_enabled(question_id, enabled):
            return None
        return self._question(question_id)

    def delete_question(self, question_id: int) -> str:
        """"deleted", "turned off" (a starter question, or one already asked: kept for the results) or "missing"."""
        return self._db.delete_question(question_id)

    def add_question(self, data: dict[str, Any]) -> dict[str, Any]:
        """Add a question after the quality gate (the same rules as the starter bank)."""
        question = clean_question(data)
        existing = [row["text"] for row in self._db.questions(include_off=True)]
        problems = validate_question(question, existing)
        if problems:
            raise ValidationError(problems)
        self._db.seed_questions([question], custom=True)
        return next(q for q in self.questions(question["subject"]) if q["text"] == question["text"])


def _level_for(rating: float) -> int:
    """The question level (1 to 5) that matches a rating best."""
    return min(range(1, 6), key=lambda level: abs(difficulty_for_level(level) - rating))


def _mean(scores: list[float]) -> float | None:
    return round(sum(scores) / len(scores), 2) if scores else None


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
