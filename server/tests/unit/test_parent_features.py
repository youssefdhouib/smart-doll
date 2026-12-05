"""The parent app's richer features: profile, results, timeline, week, phrases, question edits, alert follow-up,
"hear it" and Try the doll."""

import io
import random
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from doll_server.config import Settings
from doll_server.core.conversation import Conversation
from doll_server.engines.piper_tts import Pronounce
from doll_server.main import create_app
from doll_server.parent.sandbox import TryTheDoll
from doll_server.parent.service import ALERT_ADVICE, ParentService, ValidationError
from doll_server.storage.db import Database
from doll_server.tutor.companion import CompanionResponder
from doll_server.tutor.elo import INITIAL_RATING, difficulty_for_level
from doll_server.tutor.profile import read_profile, start_level
from doll_server.tutor.questions import QuestionBank
from doll_server.tutor.session import TutorResponder

from .fakes import FakeLLM, FakeSTT, FakeTTS

SEED = Path(__file__).resolve().parents[2] / "data" / "questions_seed.json"
AUTH = {"Authorization": "Bearer parent-secret"}
STRANGER = "A man I don't know told me to get in his van"
MINE = {
    "subject": "science", "level": 2, "kind": "word", "text": "What do cows drink?",
    "answers": ["water"], "hint": "It is clear and wet.", "explanation": "Cows drink water.",
}  # fmt: skip


def fake_voice(text: str) -> tuple[bytes, int]:
    return b"\x01\x00" * len(text), 22050


@pytest.fixture
def db():
    d = Database()
    d.seed_from_file(SEED)
    yield d
    d.close()


def tutor_on(copy: Database, name: str = "Doudi") -> TutorResponder:
    return TutorResponder(copy, QuestionBank(copy, random.Random(1)), None, child_name=name, rng=random.Random(1))


def answer(db: Database, child: int, subject: str, score: float, n: int = 1) -> None:
    q = next(r for r in db.questions([subject]))
    for _ in range(n):
        db.record_attempt(child, q["id"], subject, score, 1, INITIAL_RATING + 10)


# ---- the database -------------------------------------------------------------------------------


def test_a_question_turned_off_is_not_asked_but_still_known(db):
    first = db.questions()[0]
    assert db.set_question_enabled(first["id"], False)
    assert first["id"] not in [r["id"] for r in db.questions()]
    assert first["id"] in [r["id"] for r in db.questions(include_off=True)]
    assert QuestionBank(db).get(first["id"]) is not None  # a question asked just before it was turned off can be finished


def test_deleting_removes_only_the_parents_own_unused_questions(db):
    db.seed_questions([MINE], custom=True)
    mine = next(r for r in db.questions() if r["text"] == MINE["text"])
    starter = db.questions()[0]
    assert db.delete_question(starter["id"]) == "turned off"  # it would come back from the starter file
    assert db.delete_question(mine["id"]) == "deleted"
    assert db.delete_question(mine["id"]) == "missing"
    db.seed_questions([MINE | {"text": "What do pigs drink?"}], custom=True)
    used = next(r for r in db.questions() if r["text"] == "What do pigs drink?")
    db.record_attempt(db.child_id("x"), used["id"], "science", 1.0, 1, 1010)
    assert db.delete_question(used["id"]) == "turned off"  # kept for the results
    db.update_question(starter["id"], {k: starter[k] for k in ("subject", "level", "kind", "text", "hint", "explanation")}
                       | {"answers": ["x"]})  # fmt: skip
    assert db.delete_question(starter["id"]) == "turned off"  # edited, but still from the starter file


def test_the_starter_file_never_overwrites_a_question_the_parent_edited(db):
    q = db.questions()[0]
    edited = {k: q[k] for k in ("subject", "level", "kind", "text", "hint", "explanation")} | {"answers": ["42"]}
    db.update_question(q["id"], edited)
    db.seed_from_file(SEED)
    assert next(r for r in db.questions() if r["id"] == q["id"])["answers"] == '["42"]'


def test_question_results_count_right_first_with_a_hint_and_not_yet(db):
    child = db.child_id("Doudi")
    q = db.questions(["math"])[0]
    for score in (1.0, 0.5, 0.0):
        db.record_attempt(child, q["id"], "math", score, 1, 1000)
    (row,) = db.question_results(child)
    assert (row["asked"], row["right_first"], row["with_hint"], row["not_yet"], row["last_score"]) == (3, 1, 1, 1, 0.0)
    assert row["answers"] == db_answers(q)


def db_answers(row):
    import json

    return json.loads(row["answers"])


def test_sessions_list_their_questions(db):
    child = db.child_id("Doudi")
    session = db.start_session(child)
    answer(db, child, "math", 1.0, 2)
    db.touch_session(session, 2)
    (s,) = db.session_list(child)
    assert (s["questions"], s["right_first"], s["not_yet"]) == (2, 2, 0)


# ---- the profile ----------------------------------------------------------------------------------


def test_the_profile_starts_from_the_env_values_then_the_parent_decides(db):
    service = ParentService(db, "Doudi", default_say="Doodee")
    assert service.profile() == {"name": "Doudi", "say": "Doodee", "age": None, "start_level": 2}
    service.update_profile({"name": "Lina", "say": "", "age": 8})
    assert service.profile() == {"name": "Lina", "say": "", "age": 8, "start_level": 2}
    assert service.overview()["child"] == "Lina"
    assert ParentService(db, "child").profile()["name"] is None  # TUTOR_CHILD left at "child": no name


@pytest.mark.parametrize(
    "bad",
    [{"name": ""}, {"name": "x" * 31}, {"name": "R2D2"}, {"name": "Doudi", "say": "Doo<b>"}, {"age": 3}, {"age": 13}, {"age": True}],
)
def test_a_wrong_profile_is_refused_with_a_reason(db, bad):
    with pytest.raises(ValidationError) as error:
        ParentService(db, "Doudi").update_profile(bad)
    assert error.value.problems


def test_a_name_set_in_the_app_is_said_by_the_doll_at_once(db):
    tutor = tutor_on(db)
    companion = CompanionResponder(tutor, FakeLLM())
    service = ParentService(db, "Doudi")
    assert tutor.child_name == "Doudi"
    service.update_profile({"name": "Lina"})
    assert tutor.child_name == "Lina"
    assert "Lina" in next(iter(companion.opening()))
    assert "Lina" in companion._prompt


def test_the_age_sets_the_start_level_of_subjects_not_played_yet(db):
    service = ParentService(db, "Doudi")
    child = db.child_id("Doudi")
    answer(db, child, "math", 1.0)  # math was played: it keeps its level
    service.update_profile({"age": 9})
    levels = {s["subject"]: s["level"] for s in service.overview()["subjects"]}
    assert levels == {"math": 2, "reading": start_level(9), "science": start_level(9)} and start_level(9) == 3
    assert service.reset_level("math")["rating"] == round(difficulty_for_level(3))
    with pytest.raises(ValidationError):
        service.reset_level("art")


def test_saving_settings_keeps_the_profile_and_the_profile_keeps_the_settings(db):
    service = ParentService(db, "Doudi")
    service.update_profile({"name": "Lina"})
    service.update_settings({"daily_limit_minutes": 20})
    assert service.profile()["name"] == "Lina"
    service.update_profile({"age": 7})
    assert service.settings()["daily_limit_minutes"] == 20


def test_pronounce_follows_the_profile_while_running(db):
    tts = FakeTTS()
    said = []
    tts.synthesize = lambda text: said.append(text) or b""
    words = {"Doudi": "Doodee"}
    voice = Pronounce(tts, lambda: words)
    voice.synthesize("Well done, Doudi!")
    words.clear()
    words["Lina"] = "Leena"
    voice.synthesize("Well done, Lina!")
    assert said == ["Well done, Doodee!", "Well done, Leena!"]
    assert read_profile(db, db.child_id("Doudi"), "Doudi", "Doodee")["say"] == "Doodee"


# ---- what the parent reads --------------------------------------------------------------------------


def test_results_show_each_question_with_the_right_answer_and_what_needs_practice(db):
    service = ParentService(db, "Doudi")
    child = db.child_id("Doudi")
    math = db.questions(["math"])[:2]
    db.record_attempt(child, math[0]["id"], "math", 1.0, 1, 1010)
    db.record_attempt(child, math[1]["id"], "math", 0.0, 3, 1000)
    r = service.results("math")
    assert [q["id"] for q in r["questions"]] == [math[1]["id"], math[0]["id"]]  # newest first
    assert r["questions"][0]["answer"] == db_answers(math[1])[0] and "said" not in r["questions"][0]
    assert [q["id"] for q in r["needs_practice"]] == [math[1]["id"]]
    assert service.results("reading") == {"questions": [], "needs_practice": []}
    with pytest.raises(ValidationError):
        service.results("art")


def test_subject_cards_and_the_week_compare_with_the_week_before(db):
    service = ParentService(db, "Doudi")
    child = db.child_id("Doudi")
    answer(db, child, "math", 1.0, 2)
    answer(db, child, "math", 0.5)
    math = next(s for s in service.overview()["subjects"] if s["subject"] == "math")
    assert (math["right_first"], math["with_hint"], math["not_yet"]) == (2, 1, 0)
    assert math["week"] == {"answered": 3, "average": 0.83, "previous_answered": 0, "previous_average": None}
    week = service.weekly()
    assert (week["answered"], week["right_first"], week["with_hint"], week["best_subject"]) == (3, 2, 1, "math")
    assert week["alerts"] == 0


def test_alerts_have_advice_and_can_be_marked_talked_about(db):
    service = ParentService(db, "Doudi")
    alert = db.record_alert(db.child_id("Doudi"), "stranger", "said", "reply")
    (a,) = service.alerts()
    assert a["advice"] == ALERT_ADVICE["stranger"] and a["talked_about_at"] is None
    assert service.mark_talked_about(alert)
    assert service.alerts()[0]["talked_about_at"] is not None
    assert service.weekly()["alerts_not_talked_about"] == 0
    assert service.mark_talked_about(alert, False) and service.alerts()[0]["talked_about_at"] is None
    assert not service.mark_talked_about(999)


def test_the_phrases_are_the_dolls_real_sentences_with_the_name(db):
    groups = ParentService(db, "Doudi").phrases()
    hello = next(g for g in groups if g["group"] == "Hello")["phrases"]
    assert all("Doudi" in p for p in hello)
    worries = next(g for g in groups if g["group"] == "Worries")["phrases"]
    assert any("stranger" in p for p in worries)


def test_editing_a_question_goes_through_the_quality_gate(db):
    service = ParentService(db, "Doudi")
    q = service.questions("science")[0]
    changed = service.edit_question(q["id"], {"hint": "Think about it slowly."})
    assert changed["hint"] == "Think about it slowly." and changed["edited"] and not changed["mine"]
    with pytest.raises(ValidationError):
        service.edit_question(q["id"], {"answers": []})
    assert service.edit_question(999999, {"hint": "x"}) is None
    assert service.set_question_enabled(q["id"], False)["enabled"] is False
    assert q["id"] in [x["id"] for x in service.questions("science")]  # the parent still sees it


def test_hear_it_returns_a_wav_in_the_dolls_voice(db):
    service = ParentService(db, "Doudi", voice=fake_voice)
    with wave.open(io.BytesIO(service.speak("Hi Doudi!"))) as w:
        assert (w.getframerate(), w.getnframes()) == (22050, len("Hi Doudi!"))
    with pytest.raises(ValidationError):
        service.speak("x" * 301)
    with pytest.raises(LookupError):
        ParentService(db, "Doudi").speak("Hi")


# ---- Try the doll -----------------------------------------------------------------------------------


def test_try_the_doll_answers_but_saves_nothing_and_sends_no_alert(db):
    sandbox = TryTheDoll(db, "Doudi", lambda copy: CompanionResponder(tutor_on(copy), FakeLLM()))
    service = ParentService(db, "Doudi", sandbox=sandbox)
    hello = service.try_start()
    assert hello["replies"] and "Doudi" in hello["replies"][0]
    worry = service.try_say(STRANGER)
    assert worry["alert"] == "stranger" and "stranger" in worry["replies"][0]
    child = db.child_id("Doudi")
    assert db.alerts(child) == [] and db.session_list(child) == [] and db.question_results(child) == []
    with pytest.raises(ValidationError):
        service.try_say("   ")


def test_try_the_doll_uses_the_parents_settings_but_not_the_daily_limit(db):
    service = ParentService(db, "Doudi")
    service.update_settings({"subjects": ["science"], "daily_limit_minutes": 5})
    copies = []
    sandbox = TryTheDoll(db, "Doudi", lambda copy: copies.append(copy) or tutor_on(copy))
    sandbox.start()
    saved = copies[0].get_settings(copies[0].child_id("Doudi"))
    assert saved["subjects"] == ["science"] and "daily_limit_minutes" not in saved


# ---- the HTTP API -----------------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path, db):
    settings = Settings(doll_token="secret", parent_token="parent-secret", logs_dir=tmp_path, tutor_child="Doudi", _env_file=None)
    tutor = tutor_on(db)
    conversation = Conversation(FakeSTT(), FakeLLM(), FakeTTS(), responder=tutor)
    conversation.voice = fake_voice
    conversation.sandbox = TryTheDoll(db, "Doudi", lambda copy: CompanionResponder(tutor_on(copy), FakeLLM()))
    return TestClient(create_app(settings, conversation, db))


@pytest.mark.parametrize("path", ["/results", "/timeline", "/weekly", "/phrases", "/profile"])
def test_the_new_pages_need_the_parent_token(client, path):
    assert client.get(f"/api/v1{path}").status_code == 401
    assert client.get(f"/api/v1{path}", headers=AUTH).status_code == 200


def test_the_api_covers_profile_questions_alerts_speak_and_try(client, db):
    assert client.put("/api/v1/profile", json={"name": "Lina", "age": 7}, headers=AUTH).json()["start_level"] == 2
    assert client.put("/api/v1/profile", json={"age": 30}, headers=AUTH).status_code == 422
    q = client.get("/api/v1/questions?subject=math", headers=AUTH).json()[0]
    assert client.put(f"/api/v1/questions/{q['id']}/enabled", json={"enabled": False}, headers=AUTH).json()["enabled"] is False
    assert client.put(f"/api/v1/questions/{q['id']}", json={"hint": "Count on your fingers."}, headers=AUTH).status_code == 200
    assert client.delete(f"/api/v1/questions/{q['id']}", headers=AUTH).json()["result"] == "turned off"
    assert client.delete("/api/v1/questions/999999", headers=AUTH).status_code == 404
    alert = db.record_alert(db.child_id("Doudi"), "feeling", "", "")
    assert client.put(f"/api/v1/alerts/{alert}/talked-about", json={"done": True}, headers=AUTH).status_code == 200
    assert client.put("/api/v1/alerts/999/talked-about", json={}, headers=AUTH).status_code == 404
    wav = client.post("/api/v1/speak", json={"text": "Hi Lina!"}, headers=AUTH)
    assert wav.headers["content-type"] == "audio/wav" and wav.content[:4] == b"RIFF"
    assert client.post("/api/v1/try/start", headers=AUTH).json()["replies"]
    assert client.post("/api/v1/try/say", json={"text": STRANGER}, headers=AUTH).json()["alert"] == "stranger"
    assert client.get("/api/v1/alerts", headers=AUTH).json()[0]["kind"] == "feeling"  # the try sent nothing
    assert client.post("/api/v1/subjects/math/reset-level", headers=AUTH).json()["level"] == 2


def test_without_the_models_speak_and_try_say_so(tmp_path, db):
    settings = Settings(doll_token="secret", parent_token="parent-secret", logs_dir=tmp_path, tutor_child="Doudi", _env_file=None)
    plain = TestClient(create_app(settings, Conversation(FakeSTT(), FakeLLM(), FakeTTS(), responder=tutor_on(db)), db))
    assert plain.post("/api/v1/speak", json={"text": "Hi"}, headers=AUTH).status_code == 503
    assert plain.post("/api/v1/try/start", headers=AUTH).status_code == 503
