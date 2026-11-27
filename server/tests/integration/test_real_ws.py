"""Streamed turn with the REAL models (small profile). Skipped if the models are missing."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from doll_server.config import Settings
from doll_server.core import audio
from doll_server.main import create_app

pytestmark = pytest.mark.integration
SAMPLES = Path(__file__).resolve().parents[1] / "samples"


@pytest.fixture(scope="module")
def client(tmp_path_factory) -> TestClient:
    s = Settings(model_profile="small", doll_token="secret", tutor_mode="chat", _env_file=None)
    s.logs_dir = tmp_path_factory.mktemp("logs")
    if not (s.models_dir / "piper" / f"{s.tts_voice}.onnx").exists() or not (SAMPLES / "q01.wav").exists():
        pytest.skip("models or sample audio missing")
    try:
        import ollama

        ollama.Client(host=s.ollama_host).show(s.llm_model)
    except Exception:  # noqa: BLE001 - any failure here just means "skip this test"
        pytest.skip(f"Ollama not running or {s.llm_model} not pulled")
    return TestClient(create_app(s))


def stream_question(ws, name: str) -> tuple[list[str], bytes]:
    question, _ = audio.wav_to_pcm16((SAMPLES / name).read_bytes())
    silence = lambda s: np.zeros(int(audio.SAMPLE_RATE * s), dtype="<i2").tobytes()
    signal = silence(0.3) + question + silence(1.2)
    for i in range(0, len(signal), audio.CHUNK_BYTES):
        ws.send_bytes(signal[i : i + audio.CHUNK_BYTES])

    events, frames = [], []
    while True:
        message = ws.receive()
        if message.get("bytes") is not None:
            frames.append(message["bytes"])
        else:
            events.append(json.loads(message["text"])["type"])
            if events[-1] in ("reply_end", "error"):
                return events, b"".join(frames)


def test_the_doll_speaks_first_when_a_lesson_starts(tmp_path):
    """Tutor mode with the real models: 'start' -> greeting and a first question, really spoken."""
    s = Settings(model_profile="small", doll_token="secret", tutor_mode="tutor", db_path=tmp_path / "t.db",
                 logs_dir=tmp_path, llm_num_gpu=0, _env_file=None)  # fmt: skip
    if not (s.models_dir / "piper" / f"{s.tts_voice}.onnx").exists():
        pytest.skip("models not downloaded")
    client = TestClient(create_app(s))  # also runs the real startup warm-up
    with client.websocket_connect("/ws?token=secret") as ws:
        ws.send_text(json.dumps({"type": "start"}))
        events, frames = [], []
        while True:
            message = ws.receive()
            if message.get("bytes") is not None:
                frames.append(message["bytes"])
            else:
                events.append(json.loads(message["text"])["type"])
                if events[-1] in ("reply_end", "error"):
                    break
    assert events == ["reply_start", "reply_end"]
    assert audio.duration_s(b"".join(frames)) > 2.0  # a greeting and a question


def test_a_spoken_question_is_answered_by_streaming(client):
    with client.websocket_connect("/ws?token=secret") as ws:
        events, pcm = stream_question(ws, "q01.wav")
    assert events == ["thinking", "reply_start", "reply_end"]
    assert audio.duration_s(pcm) > 0.5
    assert np.abs(np.frombuffer(pcm, dtype="<i2")).max() > 500  # real speech, not silence


def test_two_different_questions_on_one_connection(client):
    with client.websocket_connect("/ws?token=secret") as ws:
        for name in ("q04.wav", "q09.wav"):
            events, pcm = stream_question(ws, name)
            assert events[-1] == "reply_end" and len(pcm) > 10_000
