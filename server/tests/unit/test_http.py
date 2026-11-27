import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from doll_server.config import Settings
from doll_server.core import audio
from doll_server.core.conversation import Conversation
from doll_server.main import create_app

from .fakes import FakeLLM, FakeSTT, FakeTTS

AUTH = {"Authorization": "Bearer secret"}


def speech_wav(seconds: float = 1.0, rate: int = 16_000) -> bytes:
    t = np.arange(int(rate * seconds)) / rate
    pcm = (np.sin(2 * np.pi * 300 * t) * 8000).astype("<i2").tobytes()
    return audio.pcm16_to_wav(pcm, rate)


@pytest.fixture
def parts(tmp_path):
    stt, llm, tts = FakeSTT(), FakeLLM(), FakeTTS()
    settings = Settings(doll_token="secret", logs_dir=tmp_path, max_audio_seconds=5)
    client = TestClient(create_app(settings, Conversation(stt, llm, tts)))
    return client, stt, llm, tts, tmp_path


def test_talk_returns_a_wav_reply_with_timings(parts):
    client, *_ = parts
    r = client.post("/talk", content=speech_wav(), headers=AUTH)

    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/wav"
    pcm, rate = audio.wav_to_pcm16(r.content)
    assert rate == audio.SAMPLE_RATE and len(pcm) == 146  # always the protocol rate
    assert "total_ms" in json.loads(r.headers["x-timings"])


def test_other_sample_rates_are_converted_before_the_model(parts):
    client, stt, *_ = parts
    client.post("/talk", content=speech_wav(1.0, rate=48_000), headers=AUTH)
    n_bytes, rate = stt.calls[0]
    assert rate == 16_000 and n_bytes == 16_000 * 2


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "secret"}])
def test_missing_or_wrong_token_is_rejected(parts, headers):
    client, stt, *_ = parts
    r = client.post("/talk", content=speech_wav(), headers=headers)
    assert r.status_code == 401
    assert stt.calls == []  # nothing ran


def test_invalid_audio_is_a_400(parts):
    client, *_ = parts
    assert client.post("/talk", content=b"garbage", headers=AUTH).status_code == 400


def test_too_short_and_too_long_audio_are_rejected(parts):
    client, *_ = parts
    assert client.post("/talk", content=speech_wav(0.05), headers=AUTH).status_code == 400
    assert client.post("/talk", content=speech_wav(6.0), headers=AUTH).status_code == 413


def test_an_engine_failure_is_a_503_not_a_crash(tmp_path):
    class BrokenLLM:
        def stream(self, system_prompt, user_text):
            raise RuntimeError("ollama is down")
            yield  # pragma: no cover

    settings = Settings(doll_token="secret", logs_dir=tmp_path)
    client = TestClient(create_app(settings, Conversation(FakeSTT(), BrokenLLM(), FakeTTS())))
    r = client.post("/talk", content=speech_wav(), headers=AUTH)
    assert r.status_code == 503
    assert "ollama" not in r.text  # no internal details leaked to the doll


def test_every_turn_is_logged_without_the_transcript(parts):
    client, *_, logs = parts
    client.post("/talk", content=speech_wav(), headers=AUTH)
    line = json.loads((logs / "turns.jsonl").read_text().splitlines()[0])
    assert {"ts", "audio_s", "stt_ms", "llm_ms", "tts_ms", "total_ms"} <= set(line)
    assert "two plus three" not in json.dumps(line)


def test_health_needs_no_token(parts):
    client, *_ = parts
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["profile"] == "pc"
