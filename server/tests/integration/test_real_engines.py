"""End-to-end test with the REAL models (small profile). Skipped if the models are missing.

Run:  pytest -m integration
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from doll_server.config import Settings
from doll_server.core import audio
from doll_server.main import create_app

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def settings(tmp_path_factory) -> Settings:
    s = Settings(model_profile="small", doll_token="secret", tutor_mode="chat", _env_file=None)
    s.logs_dir = tmp_path_factory.mktemp("logs")
    if not (s.models_dir / "piper" / f"{s.tts_voice}.onnx").exists():
        pytest.skip("models not downloaded (python scripts/download_models.py small)")
    try:
        import ollama

        ollama.Client(host=s.ollama_host).show(s.llm_model)
    except Exception:  # noqa: BLE001 - any failure here just means "skip this test"
        pytest.skip(f"Ollama not running or {s.llm_model} not pulled")
    return s


@pytest.fixture(scope="module")
def client(settings) -> TestClient:
    return TestClient(create_app(settings))


@pytest.fixture(scope="module")
def question_wav(settings) -> bytes:
    from doll_server.engines.piper_tts import PiperTTS

    tts = PiperTTS(settings.models_dir / "piper" / f"{settings.tts_voice}.onnx")
    pcm = audio.resample_pcm16(tts.synthesize("What is two plus three?"), tts.sample_rate)
    return audio.pcm16_to_wav(pcm)


def test_a_spoken_question_gets_a_spoken_reply(client, question_wav):
    r = client.post("/talk", content=question_wav, headers={"Authorization": "Bearer secret"})
    assert r.status_code == 200

    pcm, rate = audio.wav_to_pcm16(r.content)
    assert audio.duration_s(pcm, rate) > 0.5  # a real spoken answer, not silence
    assert max(abs(int.from_bytes(pcm[i : i + 2], "little", signed=True)) for i in range(0, len(pcm), 2000)) > 500


def test_silence_gets_a_polite_repeat_request_without_calling_the_model(client):
    silence = audio.pcm16_to_wav(b"\x00\x00" * 32_000)
    r = client.post("/talk", content=silence, headers={"Authorization": "Bearer secret"})
    assert r.status_code == 200
    assert float(r.headers["x-timings"].split('"llm_ms": ')[1].split(",")[0]) == 0.0
