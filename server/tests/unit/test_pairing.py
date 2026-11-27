import pytest
from fastapi.testclient import TestClient

from doll_server.config import Settings
from doll_server.core.conversation import Conversation
from doll_server.main import create_app
from doll_server.parent.pairing import CODE_LIFETIME_S, MAX_WRONG_TRIES, Pairing, hash_token
from doll_server.storage.db import Database

from .fakes import FakeLLM, FakeSTT, FakeTTS

MASTER = {"Authorization": "Bearer parent-secret"}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def pairing():
    db = Database()
    clock = Clock()
    yield Pairing(db, clock), db, clock
    db.close()


# ---- the code ----------------------------------------------------------------------------------


def test_a_code_has_six_digits():
    db = Database()
    code = Pairing(db).new_code()
    assert len(code) == 6 and code.isdigit()


def test_the_right_code_gives_a_token_that_works(pairing):
    p, _, _ = pairing
    device_id, token = p.redeem(p.new_code(), "Mum's phone") or (None, None)
    assert device_id and len(token) >= 40 and p.is_valid(token)


def test_a_code_works_only_once(pairing):
    p, _, _ = pairing
    code = p.new_code()
    assert p.redeem(code, "a") is not None
    assert p.redeem(code, "b") is None


def test_a_code_expires(pairing):
    p, _, clock = pairing
    code = p.new_code()
    clock.now += CODE_LIFETIME_S + 1
    assert p.redeem(code, "late") is None


def test_wrong_codes_are_refused_and_too_many_cancel_the_code(pairing):
    p, _, _ = pairing
    code = p.new_code()
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(MAX_WRONG_TRIES):
        assert p.redeem(wrong, "x") is None
    assert p.redeem(code, "x") is None  # even the right one now: it was cancelled


def test_no_code_requested_means_nothing_can_be_redeemed(pairing):
    p, _, _ = pairing
    assert p.redeem("123456", "x") is None


def test_a_new_code_replaces_the_old_one(pairing):
    p, _, _ = pairing
    first = p.new_code()
    second = p.new_code()
    if first != second:
        assert p.redeem(first, "x") is None
    assert p.redeem(second, "x") is not None


# ---- tokens ----------------------------------------------------------------------------------------


def test_only_a_hash_of_the_token_is_stored(pairing):
    p, db, _ = pairing
    _, token = p.redeem(p.new_code(), "phone")
    stored = db._conn.execute("SELECT token_hash FROM parent_devices").fetchone()[0]
    assert token not in stored and stored == hash_token(token)


def test_a_removed_phone_stops_working_and_the_others_keep_working(pairing):
    p, _, _ = pairing
    id_a, token_a = p.redeem(p.new_code(), "a")
    _, token_b = p.redeem(p.new_code(), "b")
    assert p.revoke(id_a) and not p.is_valid(token_a) and p.is_valid(token_b)
    assert not p.revoke(id_a)


def test_an_unknown_token_is_not_valid(pairing):
    assert not pairing[0].is_valid("nonsense")


def test_the_device_list_has_no_token_in_it(pairing):
    p, _, _ = pairing
    p.redeem(p.new_code(), "Dad")
    listed = p.devices()
    assert listed[0]["name"] == "Dad" and "token" not in str(listed) and "hash" not in str(listed)


def test_a_long_name_is_cut_and_an_empty_one_replaced(pairing):
    p, _, _ = pairing
    p.redeem(p.new_code(), "x" * 200)
    p.redeem(p.new_code(), "   ")
    assert [len(d["name"]) for d in p.devices()] == [40, 5]


# ---- through the HTTP API ------------------------------------------------------------------------------


@pytest.fixture
def api(tmp_path):
    db = Database()
    settings = Settings(doll_token="secret", parent_token="parent-secret", logs_dir=tmp_path, tutor_child="Mia", _env_file=None)
    app = create_app(settings, Conversation(FakeSTT(), FakeLLM(), FakeTTS()), db)
    yield TestClient(app), app
    db.close()


def test_pairing_over_http_end_to_end(api):
    client, app = api
    code = app.state.pairing.new_code()
    reply = client.post("/api/v1/pair", json={"code": code, "name": "Mum"})
    assert reply.status_code == 200
    headers = {"Authorization": f"Bearer {reply.json()['token']}"}
    assert client.get("/api/v1/overview", headers=headers).status_code == 200  # the phone's own token opens the app


def test_pairing_needs_no_token_but_a_wrong_code_is_401(api):
    client, _ = api
    assert client.post("/api/v1/pair", json={"code": "123456"}).status_code == 401


def test_a_paired_phone_can_make_a_code_for_another_phone(api):
    client, app = api
    token = client.post("/api/v1/pair", json={"code": app.state.pairing.new_code()}).json()["token"]
    code = client.post("/api/v1/pair/code", headers={"Authorization": f"Bearer {token}"}).json()["code"]
    assert client.post("/api/v1/pair", json={"code": code, "name": "Dad"}).status_code == 200


def test_making_a_code_needs_a_token(api):
    client, _ = api
    assert client.post("/api/v1/pair/code").status_code == 401


def test_removing_a_phone_closes_its_access(api):
    client, app = api
    reply = client.post("/api/v1/pair", json={"code": app.state.pairing.new_code(), "name": "Old"}).json()
    headers = {"Authorization": f"Bearer {reply['token']}"}
    assert client.delete(f"/api/v1/devices/{reply['device_id']}", headers=MASTER).status_code == 204
    assert client.get("/api/v1/overview", headers=headers).status_code == 401
    assert client.delete("/api/v1/devices/999", headers=MASTER).status_code == 404


def test_the_device_list_needs_a_token_and_shows_names_only(api):
    client, app = api
    client.post("/api/v1/pair", json={"code": app.state.pairing.new_code(), "name": "Mum"})
    assert client.get("/api/v1/devices").status_code == 401
    listed = client.get("/api/v1/devices", headers=MASTER).json()
    assert [d["name"] for d in listed] == ["Mum"] and "token" not in str(listed)


def test_the_master_token_still_works_and_a_wrong_token_does_not(api):
    client, _ = api
    assert client.get("/api/v1/overview", headers=MASTER).status_code == 200
    assert client.get("/api/v1/overview", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/api/v1/overview", headers={"Authorization": "nope"}).status_code == 401


def test_the_pairing_code_is_printed_where_the_parent_can_see_it(tmp_path, capsys):
    db = Database()
    settings = Settings(doll_token="secret", parent_token="parent-secret", logs_dir=tmp_path, _env_file=None)
    app = create_app(settings, Conversation(FakeSTT(), FakeLLM(), FakeTTS()), db)
    shown = capsys.readouterr().out  # a log line would not appear under uvicorn: it must be a plain print
    code = app.state.pairing.new_code()
    assert "pairing code:" in shown and "/app/" in shown
    first = shown.split("pairing code:")[1].split()[0]
    assert first.isdigit() and len(first) == 6 and code
    db.close()
