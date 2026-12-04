import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from doll_server.config import Settings
from doll_server.core.conversation import Conversation
from doll_server.main import create_app
from doll_server.storage.db import Database
from doll_server.tutor.questions import QuestionBank
from doll_server.tutor.session import LIMIT_REACHED, TutorResponder

from .fakes import FakeLLM, FakeSTT, FakeTTS

SEED = Path(__file__).resolve().parents[2] / "data" / "questions_seed.json"
AUTH = {"Authorization": "Bearer parent-secret"}
QUESTION = {
    "subject": "science", "level": 2, "kind": "word", "text": "What do cows drink?",
    "answers": ["water"], "hint": "It is clear and wet.", "explanation": "Cows drink water.",
}  # fmt: skip


@pytest.fixture
def parts(tmp_path):
    db = Database()
    db.seed_from_file(SEED)
    settings = Settings(doll_token="secret", parent_token="parent-secret", logs_dir=tmp_path, tutor_child="Mia", _env_file=None)
    tutor = TutorResponder(db, QuestionBank(db, random.Random(1)), None, child_name="Mia", rng=random.Random(1))
    conversation = Conversation(FakeSTT(), FakeLLM(), FakeTTS(), responder=tutor)
    client = TestClient(create_app(settings, conversation, db))
    yield client, db, tutor
    db.close()


# ---- who may ask ------------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/overview", "/progress", "/sessions", "/alerts", "/settings", "/questions"])
def test_every_parent_page_needs_the_parent_token(parts, path):
    client, *_ = parts
    assert client.get(f"/api/v1{path}").status_code == 401
    assert client.get(f"/api/v1{path}", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get(f"/api/v1{path}", headers={"Authorization": "parent-secret"}).status_code == 401


def test_the_dolls_token_does_not_open_the_parent_pages(parts):
    client, *_ = parts
    assert client.get("/api/v1/overview", headers={"Authorization": "Bearer secret"}).status_code == 401
    assert client.put("/api/v1/settings", json={"daily_limit_minutes": 5}, headers={"Authorization": "Bearer secret"}).status_code == 401
    assert client.post("/api/v1/questions", json=QUESTION, headers={"Authorization": "Bearer secret"}).status_code == 401


def test_the_parent_token_does_not_open_the_dolls_door(parts):
    client, *_ = parts
    assert client.post("/talk", content=b"x", headers=AUTH).status_code == 401


def test_without_a_database_there_are_no_parent_pages(tmp_path):
    settings = Settings(doll_token="secret", logs_dir=tmp_path, _env_file=None)
    client = TestClient(create_app(settings, Conversation(FakeSTT(), FakeLLM(), FakeTTS())))
    assert client.get("/api/v1/overview", headers=AUTH).status_code == 404
    assert client.get("/health").status_code == 200  # the doll's side is unaffected


# ---- reading ----------------------------------------------------------------------------------


def test_overview_for_a_new_child(parts):
    client, *_ = parts
    body = client.get("/api/v1/overview", headers=AUTH).json()
    assert body["child"] == "Mia" and body["today"]["minutes"] == 0 and body["alerts"] == {"count": 0, "latest": None}
    assert [s["subject"] for s in body["subjects"]] == ["math", "reading", "science"]


def test_progress_sessions_and_alerts_respect_their_limits(parts):
    client, *_ = parts
    assert len(client.get("/api/v1/progress?days=5", headers=AUTH).json()["time_per_day"]) == 5
    assert len(client.get("/api/v1/sessions?days=3", headers=AUTH).json()) == 3
    for bad in ("days=0", "days=91", "days=abc"):
        assert client.get(f"/api/v1/progress?{bad}", headers=AUTH).status_code == 422
    assert client.get("/api/v1/alerts?limit=0", headers=AUTH).status_code == 422
    assert client.get("/api/v1/alerts", headers=AUTH).json() == []


def test_a_worrying_sentence_shows_up_for_the_parent_with_the_words(parts):
    client, _, tutor = parts
    list(tutor.opening())
    "".join(tutor.reply("a stranger gave me candy"))
    alerts = client.get("/api/v1/alerts", headers=AUTH).json()
    assert [a["kind"] for a in alerts] == ["stranger"] and "stranger" not in alerts[0]["message"].lower().replace("a stranger", "")
    assert alerts[0]["said"] == "a stranger gave me candy" and "grown-up" in alerts[0]["reply"]
    assert client.get("/api/v1/overview", headers=AUTH).json()["alerts"]["latest"]["kind"] == "stranger"


def test_the_parent_can_delete_alerts(parts):
    client, _, tutor = parts
    list(tutor.opening())
    "".join(tutor.reply("a stranger gave me candy"))
    "".join(tutor.reply("I am scared"))
    first, second = client.get("/api/v1/alerts", headers=AUTH).json()
    assert client.delete(f"/api/v1/alerts/{first['id']}").status_code == 401  # the phone's token is needed
    assert client.delete(f"/api/v1/alerts/{first['id']}", headers=AUTH).status_code == 204
    assert client.delete(f"/api/v1/alerts/{first['id']}", headers=AUTH).status_code == 404
    assert [a["id"] for a in client.get("/api/v1/alerts", headers=AUTH).json()] == [second["id"]]
    assert client.delete("/api/v1/alerts", headers=AUTH).json() == {"deleted": 1}
    assert client.get("/api/v1/alerts", headers=AUTH).json() == []


# ---- settings: a change in the app changes the doll ----------------------------------------------


def test_default_settings(parts):
    client, *_ = parts
    assert client.get("/api/v1/settings", headers=AUTH).json() == {
        "subjects": ["math", "reading", "science"],
        "weights": {"math": 1.0, "reading": 1.0, "science": 1.0},
        "daily_limit_minutes": None,
    }


def test_only_the_fields_that_are_sent_change_and_null_removes_the_limit(parts):
    client, *_ = parts
    client.put("/api/v1/settings", json={"daily_limit_minutes": 30}, headers=AUTH)
    after = client.put("/api/v1/settings", json={"subjects": ["math"]}, headers=AUTH).json()
    assert after["subjects"] == ["math"] and after["daily_limit_minutes"] == 30
    assert client.put("/api/v1/settings", json={"daily_limit_minutes": None}, headers=AUTH).json()["daily_limit_minutes"] is None


def test_nonsense_settings_get_a_422_that_explains_why(parts):
    client, *_ = parts
    r = client.put("/api/v1/settings", json={"subjects": ["history"], "daily_limit_minutes": 2}, headers=AUTH)
    assert r.status_code == 422 and len(r.json()["detail"]["problems"]) == 2
    assert client.get("/api/v1/settings", headers=AUTH).json()["daily_limit_minutes"] is None  # nothing was saved
    assert client.put("/api/v1/settings", json={"daily_limit_minutes": "a lot"}, headers=AUTH).status_code == 422


def test_choosing_science_in_the_app_makes_the_doll_ask_science(parts):
    client, _, tutor = parts
    client.put("/api/v1/settings", json={"subjects": ["science"]}, headers=AUTH)
    list(tutor.opening())
    for _ in range(8):
        assert tutor.current_question.subject == "science"
        "".join(tutor.reply(tutor.current_question.answers[0]))


def test_a_daily_limit_set_in_the_app_stops_the_lesson(parts):
    client, db, tutor = parts
    client.put("/api/v1/settings", json={"daily_limit_minutes": 5}, headers=AUTH)
    list(tutor.opening())
    from .test_parent_settings import spend

    spend(db, tutor._child, 10)  # ten minutes have been played
    assert "".join(tutor.reply(tutor.current_question.answers[0])).endswith(LIMIT_REACHED)
    today = client.get("/api/v1/overview", headers=AUTH).json()["today"]
    assert today["limit_minutes"] == 5 and today["minutes"] >= 10 and today["questions"] == 1


# ---- questions --------------------------------------------------------------------------------


def test_a_question_added_in_the_app_is_in_the_bank(parts):
    client, db, _ = parts
    r = client.post("/api/v1/questions", json=QUESTION, headers=AUTH)
    assert r.status_code == 201 and r.json()["text"] == "What do cows drink?"
    assert len(client.get("/api/v1/questions", headers=AUTH).json()) == 61
    assert len(client.get("/api/v1/questions?subject=science", headers=AUTH).json()) == 21
    assert any(row["text"] == "What do cows drink?" for row in db.questions())


def test_a_bad_question_is_refused_and_every_problem_is_listed(parts):
    client, *_ = parts
    r = client.post("/api/v1/questions", json={**QUESTION, "hint": "Cows drink water.", "level": 9}, headers=AUTH)
    assert r.status_code == 422
    problems = " ".join(r.json()["detail"]["problems"])
    assert "level must be" in problems and "gives the answer away" in problems
    assert len(client.get("/api/v1/questions", headers=AUTH).json()) == 60


def test_a_question_with_a_missing_field_is_a_422(parts):
    client, *_ = parts
    assert client.post("/api/v1/questions", json={"subject": "math"}, headers=AUTH).status_code == 422


def test_the_same_question_twice_is_refused(parts):
    client, *_ = parts
    assert client.post("/api/v1/questions", json=QUESTION, headers=AUTH).status_code == 201
    assert client.post("/api/v1/questions", json=QUESTION, headers=AUTH).status_code == 422


# ---- for the app developer ---------------------------------------------------------------------


def test_the_api_describes_itself_for_the_app_developer(parts):
    client, *_ = parts
    paths = client.get("/openapi.json").json()["paths"]
    assert {"/api/v1/overview", "/api/v1/settings", "/api/v1/questions", "/api/v1/alerts"} <= set(paths)
    assert client.get("/docs").status_code == 200
