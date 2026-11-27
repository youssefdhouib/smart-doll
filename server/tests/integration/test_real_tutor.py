"""A whole lesson with the REAL models: the child's spoken answer is heard by Whisper, checked by the
tutor, graded and saved. Skipped if the models are missing."""

from __future__ import annotations

import random

import pytest

from doll_server.config import Settings
from doll_server.core.audio import SAMPLE_RATE, resample_pcm16
from doll_server.core.conversation import Conversation
from doll_server.engines.ollama_llm import OllamaLLM
from doll_server.engines.piper_tts import PiperTTS
from doll_server.engines.whisper_stt import WhisperSTT
from doll_server.storage.db import Database
from doll_server.tutor import elo
from doll_server.tutor.safety import make_filter
from doll_server.tutor.session import TutorResponder

from ..unit.fakes import Q1, Q2, Q3, ScriptedBank

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def parts(tmp_path_factory):
    s = Settings(model_profile="small", tutor_mode="tutor", _env_file=None)
    if not (s.models_dir / "piper" / f"{s.tts_voice}.onnx").exists():
        pytest.skip("models not downloaded")
    try:
        import ollama

        ollama.Client(host=s.ollama_host).show(s.llm_model)
    except Exception:  # noqa: BLE001 - any failure here just means "skip this test"
        pytest.skip(f"Ollama not running or {s.llm_model} not pulled")

    stt = WhisperSTT(s.stt_model, s.models_dir / "whisper")
    tts = PiperTTS(s.models_dir / "piper" / f"{s.tts_voice}.onnx")
    llm = OllamaLLM(s.llm_model, s.ollama_host, max_tokens=s.llm_max_tokens, num_gpu=0)
    db = Database(tmp_path_factory.mktemp("db") / "tutor.db")
    tutor = TutorResponder(db, ScriptedBank(db, [Q1, Q2, Q3]), llm, rng=random.Random(0))
    conversation = Conversation(stt, llm, tts, responder=tutor, sentence_filter=make_filter())
    return conversation, tutor, db, tts, stt


def child_says(tts, text: str) -> bytes:
    return resample_pcm16(tts.synthesize(text), tts.sample_rate, SAMPLE_RATE)


def test_expected_answers_never_make_the_recognition_invent_an_answer(parts):
    """Leaning towards the expected answer must not turn silence, noise or another word into it."""
    import numpy as np

    _, _, _, tts, stt = parts
    rng = np.random.default_rng(0)
    hotwords = ("2", "two", "cold", "honey")
    silence = bytes(SAMPLE_RATE * 2 * 2)
    hiss = (rng.standard_normal(SAMPLE_RATE * 2) * 150).astype("<i2").tobytes()  # quiet room noise
    loud_noise = (rng.standard_normal(SAMPLE_RATE * 2) * 3000).astype("<i2").tobytes()
    for clip in (silence, hiss, loud_noise):
        assert stt.transcribe(clip, SAMPLE_RATE, hotwords).lower().strip(" .") not in {"2", "two", "cold", "honey"}

    for other in ("banana", "elephant", "I like pizza"):
        heard = stt.transcribe(child_says(tts, other), SAMPLE_RATE, hotwords).lower()
        assert not any(word in heard for word in ("two", "cold", "honey")) and "2" not in heard


def test_a_whole_lesson_with_a_spoken_right_answer_and_a_spoken_wrong_one(parts):
    conversation, tutor, db, tts, stt = parts

    # 1. The child wakes the doll: greeting and the first question, really spoken.
    first = conversation.respond(child_says(tts, "hello buddy"), SAMPLE_RATE)
    assert first.reply_text.endswith(Q1.text)
    heard = stt.transcribe(first.audio, SAMPLE_RATE).lower()
    assert "one plus one" in heard.replace("1 plus 1", "one plus one")

    # 2. "two" is heard, recognised as right, praised, and the level goes up.
    second = conversation.respond(child_says(tts, "two"), SAMPLE_RATE)
    assert second.transcript.lower().strip(" .") in {"two", "2"}
    assert second.reply_text.endswith(Q2.text)
    assert db.rating(tutor._child, "math")[0] > elo.INITIAL_RATING

    # 3. A wrong spoken answer gets the hint and the same question stays.
    third = conversation.respond(child_says(tts, "warm"), SAMPLE_RATE)
    assert Q2.hint in third.reply_text
    assert tutor.current_question.text == Q2.text

    # 4. The results are saved, without anything the child said.
    assert db.summary(tutor._child)[0]["answered"] == 1
