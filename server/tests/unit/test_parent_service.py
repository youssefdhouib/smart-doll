import json
from pathlib import Path

import pytest

from doll_server.parent.service import ALERT_MESSAGES, ParentService, ValidationError
from doll_server.storage.db import Database
from doll_server.tutor.elo import INITIAL_RATING

SEED = Path(__file__).resolve().parents[2] / "data" / "questions_seed.json"

NEW_QUESTION = {
    "subject": "science",
    "level": 2,
    "kind": "word",
    "text": "What do cows drink?",
    "answers": ["water"],
    "hint": "It is clear and wet.",
    "explanation": "Cows drink water.",
}


@pytest.fixture
def parts():
    db = Database()
    db.seed_from_file(SEED)
    service = ParentService(db, "Mia")
    yield service, db
    db.close()


# ---- reading --------------------------------------------------------------------------------


def test_a_new_child_has_a_clean_overview(parts):
    service, _ = parts
    o = service.overview()
    assert o["child"] == "Mia"
    assert o["today"] == {"minutes": 0.0, "questions": 0, "limit_minutes": None}
    assert [s["subject"] for s in o["subjects"]] == ["math", "reading", "science"]
    assert all(s["answered"] == 0 and s["average_score"] is None and s["rating"] == round(INITIAL_RATING) for s in o["subjects"])
    assert o["alerts"] == {"count": 0, "latest": None}


def test_the_overview_shows_the_levels_and_scores_after_playing(parts):
    service, db = parts
    q = db.questions(["math"])[0]
    db.record_attempt(service._child, q["id"], "math", 1.0, 1, 1250.0)
    db.record_attempt(service._child, q["id"], "math", 0.5, 2, 1260.0)
    math = next(s for s in service.overview()["subjects"] if s["subject"] == "math")
    assert math["answered"] == 2 and math["average_score"] == 0.75 and math["rating"] == 1260 and math["level"] == 4


@pytest.mark.parametrize(("rating", "level"), [(500, 1), (850, 1), (1000, 2), (1100, 3), (1300, 4), (1450, 5), (3000, 5)])
def test_a_rating_is_shown_as_a_level_from_1_to_5(parts, rating, level):
    service, db = parts
    q = db.questions(["math"])[0]
    db.record_attempt(service._child, q["id"], "math", 1.0, 1, float(rating))
    assert next(s for s in service.overview()["subjects"] if s["subject"] == "math")["level"] == level


def test_progress_has_results_and_time_per_day(parts):
    service, db = parts
    q = db.questions(["math"])[0]
    db.record_attempt(service._child, q["id"], "math", 1.0, 1, 1010.0)
    p = service.progress(days=7)
    assert len(p["time_per_day"]) == 7 and p["daily_results"][-1]["answered"] == 1
    assert service.progress(days=10_000)["time_per_day"].__len__() == 90  # the app cannot ask for years of data


def test_alerts_come_with_a_message_a_parent_can_read_and_the_sentence(parts):
    service, db = parts
    db.record_alert(service._child, "stranger")
    db.record_alert(service._child, "serious", "he hit me", "Please tell a grown-up.")
    alerts = service.alerts()
    assert [a["kind"] for a in alerts] == ["serious", "stranger"]  # newest first
    assert alerts[0]["message"] == ALERT_MESSAGES["serious"] and set(alerts[0]) == {"id", "at", "kind", "message", "said", "reply", "has_audio", "talked_about_at", "advice"}
    assert alerts[0]["said"] == "he hit me" and alerts[1]["said"] == ""
    assert service.overview()["alerts"]["count"] == 2 and service.overview()["alerts"]["latest"]["kind"] == "serious"


def test_every_alert_category_has_a_parent_message():
    from doll_server.tutor.guardrails import ALERT_KINDS

    assert set(ALERT_MESSAGES) == ALERT_KINDS and all(len(m) > 20 for m in ALERT_MESSAGES.values())


# ---- settings -------------------------------------------------------------------------------


def test_the_default_settings_are_all_subjects_equal_and_no_limit(parts):
    assert parts[0].settings() == {
        "subjects": ["math", "reading", "science"],
        "weights": {"math": 1.0, "reading": 1.0, "science": 1.0},
        "daily_limit_minutes": None,
    }


def test_only_what_is_sent_is_changed(parts):
    service, _ = parts
    service.update_settings({"daily_limit_minutes": 30})
    s = service.update_settings({"subjects": ["math", "science"], "weights": {"math": 60, "science": 40}})
    assert s["subjects"] == ["math", "science"] and s["daily_limit_minutes"] == 30
    assert s["weights"] == {"math": 60.0, "reading": 1.0, "science": 40.0}


def test_the_limit_can_be_removed_again(parts):
    service, _ = parts
    service.update_settings({"daily_limit_minutes": 30})
    assert service.update_settings({"daily_limit_minutes": None})["daily_limit_minutes"] is None


def test_the_doll_sees_the_new_settings_at_once(parts):
    service, db = parts
    service.update_settings({"subjects": ["science"], "daily_limit_minutes": 15})
    assert db.get_settings(service._child)["subjects"] == ["science"]


@pytest.mark.parametrize(
    ("changes", "fragment"),
    [
        ({"subjects": []}, "at least one subject"),
        ({"subjects": ["history"]}, "subjects must be some of"),
        ({"subjects": ["math", "math"]}, "no repeats"),
        ({"weights": {"math": -1}}, "weights must be numbers"),
        ({"weights": {"math": 5000}}, "weights must be numbers"),
        ({"weights": {"history": 1}}, "weights must be numbers"),
        ({"weights": {"math": "a lot"}}, "weights must be numbers"),
        ({"subjects": ["math"], "weights": {"math": 0}}, "weight above 0"),
        ({"daily_limit_minutes": 1}, "daily limit"),
        ({"daily_limit_minutes": 1000}, "daily limit"),
        ({"daily_limit_minutes": "30"}, "daily limit"),
        ({"daily_limit_minutes": 12.5}, "daily limit"),
        ({"daily_limit_minutes": True}, "daily limit"),
    ],
)
def test_nonsense_settings_are_refused_with_a_reason_and_nothing_is_saved(parts, changes, fragment):
    service, db = parts
    before = service.settings()
    with pytest.raises(ValidationError) as refused:
        service.update_settings(changes)
    assert any(fragment in p for p in refused.value.problems)
    assert service.settings() == before and db.get_settings(service._child) is None


def test_unknown_keys_in_the_settings_are_ignored(parts):
    service, _ = parts
    assert "hack" not in service.update_settings({"hack": 1, "daily_limit_minutes": 20})


# ---- questions ------------------------------------------------------------------------------


def test_a_good_question_is_added_and_the_doll_can_use_it(parts):
    service, _ = parts
    added = service.add_question(NEW_QUESTION)
    assert added["id"] > 60 and added["text"] == "What do cows drink?" and added["answers"] == ["water"]
    assert any(q["text"] == "What do cows drink?" for q in service.questions("science"))
    assert len(service.questions()) == 61


def test_a_bad_question_is_refused_with_every_problem_listed(parts):
    service, _ = parts
    with pytest.raises(ValidationError) as refused:
        service.add_question({**NEW_QUESTION, "hint": "Cows drink water.", "explanation": "Cows are thirsty."})
    problems = " ".join(refused.value.problems)
    assert "gives the answer away" in problems and "explanation must contain the answer" in problems
    assert len(service.questions()) == 60


def test_the_same_question_cannot_be_added_twice(parts):
    service, _ = parts
    service.add_question(NEW_QUESTION)
    with pytest.raises(ValidationError, match="already in the bank"):
        service.add_question({**NEW_QUESTION, "text": "what do COWS drink?"})


def test_what_the_parent_typed_is_tidied(parts):
    service, _ = parts
    added = service.add_question({**NEW_QUESTION, "subject": " Science ", "answers": [" Water ", "WATER"]})
    assert added["subject"] == "science" and added["answers"] == ["water"]


def test_questions_can_be_listed_by_subject(parts):
    service, _ = parts
    assert {q["subject"] for q in service.questions("math")} == {"math"} and len(service.questions("math")) == 20
    assert service.questions("history") == []


def test_the_service_returns_plain_json_data(parts):
    service, _ = parts
    for data in (service.overview(), service.progress(), service.settings(), service.alerts(), service.questions()):
        json.dumps(data)  # would raise if anything were not plain data
