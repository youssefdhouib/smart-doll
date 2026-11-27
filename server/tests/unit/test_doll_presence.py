"""The doll sleeps, loses its Wi-Fi, reconnects: the server and the parent app must cope."""

import json
import random

import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from doll_server.config import Settings
from doll_server.core import audio
from doll_server.core.conversation import Conversation
from doll_server.doll_status import DollStatus
from doll_server.main import create_app
from doll_server.storage.db import Database
from doll_server.tutor.session import TutorResponder

from .fakes import Q1, Q2, Q3, FakeLLM, FakeSTT, FakeTTS, ScriptedBank

URL = "/ws?token=secret"
PARENT = {"Authorization": "Bearer parent-secret"}
CHUNK = audio.CHUNK_BYTES


def noise(seconds: float, amplitude: float) -> bytes:
    rng = np.random.default_rng(0)
    return (rng.standard_normal(int(audio.SAMPLE_RATE * seconds)) * amplitude).astype("<i2").tobytes()


SPEECH = noise(0.3, 0) + noise(1.0, 3000) + noise(1.2, 0)


def send_audio(ws, pcm: bytes) -> None:
    for i in range(0, len(pcm), CHUNK):
        ws.send_bytes(pcm[i : i + CHUNK])


def read_reply(ws) -> list[str]:
    types = []
    while True:
        message = ws.receive()
        if message.get("text") is not None:
            types.append(json.loads(message["text"])["type"])
            if types[-1] in ("reply_end", "error", "idle"):
                return types


@pytest.fixture
def parts(tmp_path):
    db = Database()
    stt = FakeSTT("hello")
    tutor = TutorResponder(db, ScriptedBank(db, [Q1, Q2, Q3]), None, rng=random.Random(0))
    conversation = Conversation(stt, FakeLLM(), FakeTTS(), responder=tutor)
    settings = Settings(doll_token="secret", parent_token="parent-secret", logs_dir=tmp_path, _env_file=None)
    app = create_app(settings, conversation, db)
    yield app, stt, tutor
    db.close()


# ---- the status object ----------------------------------------------------------------------


def test_a_new_status_says_the_doll_was_never_seen():
    assert DollStatus().snapshot() == {"online": False, "last_seen": None, "battery_percent": None}


def test_connecting_and_disconnecting():
    status = DollStatus()
    status.connect()
    assert status.snapshot()["online"] and status.snapshot()["last_seen"]
    status.disconnect()
    assert not status.snapshot()["online"] and status.snapshot()["last_seen"]  # but it was seen


@pytest.mark.parametrize("good", [0, 1, 87, 100])
def test_a_valid_battery_level_is_kept(good):
    status = DollStatus()
    assert status.set_battery(good) and status.snapshot()["battery_percent"] == good


@pytest.mark.parametrize("bad", [-1, 101, 150, 50.5, "87", "full", None, True, [], {}])
def test_nonsense_battery_levels_are_ignored(bad):
    status = DollStatus()
    status.set_battery(60)
    assert not status.set_battery(bad) and status.snapshot()["battery_percent"] == 60


# ---- the doll's connection ----------------------------------------------------------------------


def test_the_doll_is_online_while_connected_and_offline_after(parts):
    app, *_ = parts
    client = TestClient(app)
    assert not app.state.doll_status.snapshot()["online"]
    with client.websocket_connect(URL) as ws:
        ws.send_text(json.dumps({"type": "hello"}))
        ws.receive_json()
        assert app.state.doll_status.snapshot()["online"]
    assert not app.state.doll_status.snapshot()["online"]


def test_a_refused_connection_never_looks_like_a_doll(parts):
    app, *_ = parts
    with pytest.raises(WebSocketDisconnect), TestClient(app).websocket_connect("/ws?token=wrong"):
        pass
    assert not app.state.doll_status.snapshot()["online"] and app.state.doll_status.snapshot()["last_seen"] is None


def test_the_battery_level_the_doll_reports_is_remembered_and_junk_is_ignored(parts):
    app, *_ = parts
    with TestClient(app).websocket_connect(URL) as ws:
        ws.send_text(json.dumps({"type": "status", "battery": 87}))
        ws.send_text(json.dumps({"type": "status", "battery": 250}))  # nonsense: ignored
        ws.send_text(json.dumps({"type": "status", "battery": "full"}))
        ws.send_text("not even json")
        ws.send_text(json.dumps({"type": "hello"}))
        ws.receive_json()  # the messages before it have all been handled
    assert app.state.doll_status.snapshot()["battery_percent"] == 87


def test_every_message_from_the_doll_counts_as_a_sign_of_life(parts):
    app, *_ = parts
    status = app.state.doll_status
    with TestClient(app).websocket_connect(URL) as ws:
        first = status.snapshot()["last_seen"]
        ws.send_text(json.dumps({"type": "hello"}))
        ws.receive_json()
        assert status.snapshot()["last_seen"] >= first


def test_a_new_connection_replaces_an_old_one_that_may_be_dead(parts):
    app, *_ = parts
    with TestClient(app) as client:  # one event loop for both connections, like the real server
        with client.websocket_connect(URL) as old:
            old.send_text(json.dumps({"type": "hello"}))
            old.receive_json()
            with client.websocket_connect(URL) as new:
                with pytest.raises(WebSocketDisconnect) as taken_over:
                    old.receive_text()
                assert taken_over.value.code == 4000  # "another connection took over"

                new.send_text(json.dumps({"type": "hello"}))
                assert new.receive_json() == {"type": "ready"}
                assert app.state.doll_status.snapshot()["online"]  # the old one ending did not mark the doll offline
        assert not app.state.doll_status.snapshot()["online"]


# ---- reconnecting in the middle of a lesson ----------------------------------------------------------


def test_after_a_lost_connection_the_lesson_goes_on_where_it_was(parts):
    app, stt, tutor = parts
    client = TestClient(app)
    with client.websocket_connect(URL) as ws:
        ws.send_text(json.dumps({"type": "start"}))
        read_reply(ws)  # greeting + the first question
    assert tutor.current_question.text == Q1.text  # the Wi-Fi drops here

    stt.text = "two"
    with client.websocket_connect(URL) as ws:  # the doll reconnects and just keeps streaming, no "start"
        send_audio(ws, SPEECH)
        assert read_reply(ws)[-1] == "reply_end"
    assert tutor.current_question.text == Q2.text  # the answer to the SAME question was understood


def test_start_after_waking_up_again_begins_a_new_lesson(parts):
    app, _, tutor = parts
    client = TestClient(app)
    with client.websocket_connect(URL) as ws:
        ws.send_text(json.dumps({"type": "start"}))
        read_reply(ws)
    first = tutor.current_question.text
    with client.websocket_connect(URL) as ws:
        ws.send_text(json.dumps({"type": "start"}))  # woken by the wake word: a new lesson
        types = read_reply(ws)
    assert types == ["reply_start", "reply_end"] and tutor.current_question is not None and first


# ---- what the parent sees ------------------------------------------------------------------------


def test_the_parent_app_sees_whether_the_doll_is_online_and_its_battery(parts):
    app, *_ = parts
    client = TestClient(app)
    before = client.get("/api/v1/overview", headers=PARENT).json()["doll"]
    assert before == {"online": False, "last_seen": None, "battery_percent": None}
    with client.websocket_connect(URL) as ws:
        ws.send_text(json.dumps({"type": "status", "battery": 64}))
        ws.send_text(json.dumps({"type": "hello"}))
        ws.receive_json()
        during = client.get("/api/v1/overview", headers=PARENT).json()["doll"]
        assert during["online"] and during["battery_percent"] == 64 and during["last_seen"]
    after = client.get("/api/v1/overview", headers=PARENT).json()["doll"]
    assert not after["online"] and after["battery_percent"] == 64  # the last known level is kept
