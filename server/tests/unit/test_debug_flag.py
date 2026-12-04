import pytest
from fastapi.testclient import TestClient

from doll_server.config import Settings
from doll_server.core.conversation import Conversation
from doll_server.main import create_app
from doll_server.storage.db import Database

from .fakes import FakeLLM, FakeSTT, FakeTTS

PARENT = {"Authorization": "Bearer parent-secret"}


def make(tmp_path, **extra):
    db = Database()
    settings = Settings(doll_token="secret", parent_token="parent-secret", logs_dir=tmp_path, _env_file=None, **extra)
    return create_app(settings, Conversation(FakeSTT(), FakeLLM(), FakeTTS()), db), db


def test_the_debug_trace_is_off_by_default_so_nothing_a_child_says_is_kept(tmp_path):
    app, db = make(tmp_path)
    client = TestClient(app)
    assert app.state.debug_trace is None
    assert client.get("/api/v1/debug/trace", headers=PARENT).status_code == 404  # no transcript and no audio can be read
    assert client.get("/api/v1/debug/audio/1/input", headers=PARENT).status_code == 404
    db.close()


def test_switched_on_it_serves_the_trace_and_says_so_loudly(tmp_path, capsys):
    app, db = make(tmp_path, debug_trace=True, vad_end_silence_ms=650)
    assert "DEBUG_TRACE is ON" in capsys.readouterr().out
    reply = TestClient(app).get("/api/v1/debug/trace", headers=PARENT)
    assert reply.status_code == 200 and reply.json()["end_of_speech_ms"] == 650  # the wait for silence is part of the felt delay
    db.close()


def test_the_debug_pages_still_need_the_parent_token(tmp_path):
    app, db = make(tmp_path, debug_trace=True)
    client = TestClient(app)
    assert client.get("/api/v1/debug/trace").status_code == 401
    assert client.get("/api/v1/debug/trace", headers={"Authorization": "Bearer secret"}).status_code == 401  # the doll's token is not enough
    db.close()


def test_a_finished_turn_keeps_the_timings_the_latency_panel_adds_up(tmp_path):
    app, db = make(tmp_path, debug_trace=True)
    trace = app.state.debug_trace
    turn = trace.start_turn("ws", b"\x00\x01" * 160)
    trace.finish_turn(turn, transcript="five", heard=True, sentences=["Yes!"], reply_text="Yes!", reply_pcm=b"\x01\x02" * 80, ws_frames=1,
                      timings={"stt_ms": 210.0, "llm_first_token_ms": 40.0, "llm_ms": 60.0, "tts_ms": 300.0, "ttfa_ms": 520.0, "total_ms": 800.0})
    record = trace.snapshot()["turns"][0]
    assert record["whisper"]["stt_ms"] == 210.0 and record["llm"]["first_token_ms"] == 40.0 and record["tts"]["ttfa_ms"] == 520.0
    db.close()


@pytest.mark.parametrize("name", ["index.html", "app.js", "style.css"])
def test_the_latency_panel_has_no_external_address(name):
    from pathlib import Path

    text = (Path(__file__).resolve().parents[2] / "src" / "doll_server" / "web" / name).read_text(encoding="utf-8")
    assert "http://" not in text.replace("http://<", "") and "https://" not in text
