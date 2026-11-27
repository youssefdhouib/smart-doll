"""What the parent chooses in the app must change what the doll does, and the time spent must be counted."""

import random
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from doll_server.storage.db import Database
from doll_server.tutor.questions import QuestionBank
from doll_server.tutor.session import LIMIT_REACHED, TutorResponder

SEED = Path(__file__).resolve().parents[2] / "data" / "questions_seed.json"


@pytest.fixture
def db():
    database = Database()
    database.seed_from_file(SEED)
    yield database
    database.close()


def make(db, seed=1):
    return TutorResponder(db, QuestionBank(db, random.Random(seed)), None, child_name="Mia", rng=random.Random(seed))


def say(t, text):
    return "".join(t.reply(text))


def spend(db, child, minutes, days_ago=0):
    """Pretend the child already played `minutes` minutes (a finished session on a given day)."""
    start = datetime.now(UTC) - timedelta(days=days_ago, minutes=minutes + 1)
    session = db.start_session(child)
    db._conn.execute(
        "UPDATE sessions SET started_at = ?, last_seen_at = ? WHERE id = ?",
        (start.isoformat(timespec="seconds"), (start + timedelta(minutes=minutes)).isoformat(timespec="seconds"), session),
    )
    db._conn.commit()


def answer_right(t):
    return say(t, t.current_question.answers[0])


# ---- database: settings and sessions ----------------------------------------------------------


def test_settings_are_saved_per_child_and_replaced_as_a_whole(db):
    mia, tom = db.child_id("Mia"), db.child_id("Tom")
    assert db.get_settings(mia) is None
    db.set_settings(mia, {"subjects": ["math"], "daily_limit_minutes": 20})
    db.set_settings(mia, {"subjects": ["science"]})
    assert db.get_settings(mia) == {"subjects": ["science"]}
    assert db.get_settings(tom) is None


def test_time_spent_is_counted_per_day(db):
    child = db.child_id("Mia")
    spend(db, child, 12)
    spend(db, child, 8)
    spend(db, child, 30, days_ago=1)
    days = db.sessions_per_day(child, 3)
    assert [d["minutes"] for d in days] == [0.0, 30.0, 20.0]  # two days ago, yesterday, today (oldest first)
    assert db.minutes_today(child) == 20.0


def test_days_without_play_are_zero_not_missing(db):
    days = db.sessions_per_day(db.child_id("Mia"), 7)
    assert len(days) == 7 and all(d["minutes"] == 0 and d["questions"] == 0 for d in days)


def test_daily_results_group_the_answers_by_day(db):
    child = db.child_id("Mia")
    q = db.questions(["math"])[0]
    db.record_attempt(child, q["id"], "math", 1.0, 1, 1010.0)
    db.record_attempt(child, q["id"], "math", 0.0, 2, 990.0)
    today = db.daily_results(child, 14)
    assert len(today) == 1 and today[0]["answered"] == 2 and today[0]["average"] == 0.5


# ---- the tutor obeys the settings ---------------------------------------------------------------


def test_only_the_chosen_subjects_are_asked(db):
    t = make(db)
    db.set_settings(t._child, {"subjects": ["science"]})
    list(t.opening())
    seen = set()
    for _ in range(12):
        seen.add(t.current_question.subject)
        answer_right(t)
    assert seen == {"science"}


def test_a_change_applies_to_the_very_next_question(db):
    t = make(db)
    db.set_settings(t._child, {"subjects": ["math"]})
    list(t.opening())
    assert t.current_question.subject == "math"
    db.set_settings(t._child, {"subjects": ["reading"]})  # the parent changes it in the app
    answer_right(t)
    assert t.current_question.subject == "reading"


def test_subject_weights_decide_how_often_each_subject_comes(db):
    child = db.child_id("Mia")
    bank = QuestionBank(db, random.Random(4))
    weights = {"math": 6, "reading": 0, "science": 4}
    counts = Counter(bank.next_question(child, ["math", "reading", "science"], weights).subject for _ in range(600))
    assert counts["reading"] == 0
    assert 0.5 < counts["math"] / 600 < 0.7 and 0.3 < counts["science"] / 600 < 0.5


def test_without_weights_every_subject_has_the_same_chance(db):
    child = db.child_id("Mia")
    bank = QuestionBank(db, random.Random(2))
    counts = Counter(bank.next_question(child, ["math", "reading", "science"]).subject for _ in range(600))
    assert len(counts) == 3 and all(150 < n < 250 for n in counts.values())


def test_all_weights_at_zero_falls_back_to_equal_chances(db):
    child = db.child_id("Mia")
    q = QuestionBank(db, random.Random(1)).next_question(child, ["math", "science"], {"math": 0, "science": 0})
    assert q.subject in {"math", "science"}


# ---- the daily limit --------------------------------------------------------------------------


def test_no_limit_means_the_lesson_always_starts(db):
    t = make(db)
    spend(db, t._child, 500)
    assert "Let us learn together" in say(t, "hi")


def test_when_the_limit_is_already_used_up_the_doll_says_goodbye_instead_of_starting(db):
    t = make(db)
    db.set_settings(t._child, {"daily_limit_minutes": 20})
    spend(db, t._child, 25)
    assert "".join(t.opening()) == LIMIT_REACHED
    assert t.current_question is None
    assert say(t, "hello again") == LIMIT_REACHED  # also when the child speaks first


def test_the_lesson_ends_after_the_question_that_was_running_when_the_limit_is_reached(db):
    t = make(db)
    db.set_settings(t._child, {"daily_limit_minutes": 20})
    list(t.opening())  # a lesson starts, the time is not used up yet
    spend(db, t._child, 25)  # time passes
    assert t.current_question is not None
    out = answer_right(t)
    assert out.endswith(LIMIT_REACHED) and t.current_question is None


def test_a_limit_below_the_time_spent_today_does_not_block_tomorrow(db):
    t = make(db)
    db.set_settings(t._child, {"daily_limit_minutes": 20})
    spend(db, t._child, 90, days_ago=1)  # yesterday only
    assert "Let us learn together" in "".join(t.opening())


def test_raising_the_limit_in_the_app_lets_the_child_play_again(db):
    t = make(db)
    db.set_settings(t._child, {"daily_limit_minutes": 20})
    spend(db, t._child, 25)
    assert "".join(t.opening()) == LIMIT_REACHED
    db.set_settings(t._child, {"daily_limit_minutes": 60})
    assert "Let us learn together" in "".join(t.opening())


# ---- sessions are recorded ------------------------------------------------------------------


def test_each_wake_up_is_a_session_and_finished_questions_are_counted(db):
    t = make(db)
    list(t.opening())
    answer_right(t)
    answer_right(t)
    today = db.sessions_per_day(t._child, 1)[-1]
    assert today["questions"] == 2
    t.reset()
    list(t.opening())  # woken again: a second session
    rows = db._conn.execute("SELECT COUNT(*) AS n FROM sessions WHERE child_id = ?", (t._child,)).fetchone()
    assert rows["n"] == 2


def test_a_question_with_a_wrong_answer_is_counted_only_when_it_is_finished(db):
    t = make(db)
    list(t.opening())
    say(t, "banana")  # hint, not finished
    assert db.sessions_per_day(t._child, 1)[-1]["questions"] == 0
    say(t, "banana")  # revealed, finished
    assert db.sessions_per_day(t._child, 1)[-1]["questions"] == 1


def test_nothing_the_child_said_is_stored_in_the_sessions(db):
    columns = {row[1] for row in db._conn.execute("PRAGMA table_info(sessions)")}
    assert columns == {"id", "child_id", "started_at", "last_seen_at", "questions"}
