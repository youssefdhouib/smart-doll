"""Settings loaded from environment variables or a .env file.

A model PROFILE picks a matching set of models ("small" fits a 1 GB Raspberry Pi,
"pc" uses the PC's power). Any single model can still be overridden in .env.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_DIR = Path(__file__).resolve().parents[2]

PROFILES: dict[str, dict[str, str]] = {
    "small": {"stt_model": "tiny.en", "llm_model": "qwen2.5:0.5b", "tts_voice": "en_US-lessac-low"},
    "pc": {"stt_model": "base.en", "llm_model": "qwen2.5:3b", "tts_voice": "en_US-lessac-medium"},
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    model_profile: Literal["small", "pc"] = "pc"

    # None = take the value from the profile
    stt_model: str | None = None
    llm_model: str | None = None
    tts_voice: str | None = None

    warm_up: bool = True  # run every model once at startup, so the first turn is not 7 s slower
    stt_device: str = "cpu"
    stt_compute_type: str = "int8"
    ollama_host: str = "http://localhost:11434"
    llm_max_tokens: int = 80
    llm_temperature: float = 0.6
    llm_num_gpu: int | None = None  # 0 = CPU only (to mimic a Raspberry Pi); None = automatic

    models_dir: Path = SERVER_DIR / "models"
    logs_dir: Path = SERVER_DIR / "logs"

    # What the doll does after the wake word:
    #   "talk_first" asks "talk or play?": free talk, and the question game when the child wants it (tutor/companion.py)
    #   "tutor" starts the lesson at once (questions, answers, levels)
    #   "chat" is the bare free conversation of Phases 1 and 2 (used as the benchmark baseline)
    tutor_mode: Literal["talk_first", "tutor", "chat"] = "talk_first"
    talk_offer_after: int = 3  # in talk_first mode, the doll offers the game after this many talking turns
    tutor_subjects: list[str] = ["math", "reading", "science"]
    tutor_child: str = "child"  # the child's first name: results are saved under it and the doll says it ("child" = none)
    # How the voice should pronounce the name, if Piper reads it wrong (Piper says "Doudi" as "Dow-dee";
    # "Doodee" gives "Doo-dee"). Only the sound changes: the parent app still shows TUTOR_CHILD.
    tutor_child_say: str = ""
    tutor_llm_feedback: bool = True  # False = ready-made sentences only (faster, no model call)
    db_path: Path = SERVER_DIR / "data" / "tutor.db"
    questions_seed: Path = SERVER_DIR / "data" / "questions_seed.json"

    host: str = "0.0.0.0"
    port: int = 8000
    doll_token: str = "change-me"
    parent_token: str = "change-me-parent"  # the parent app's own secret, different from the doll's
    max_audio_seconds: float = 30.0

    # End-of-speech detection for the WebSocket (core/endpointing.py)
    vad_min_rms: float = 300.0  # quietest sound counted as speech (16-bit RMS); tune with the real mic
    vad_end_silence_ms: int = 1200  # children pause mid-sentence; 700 cut them off in the first voice test
    vad_no_speech_ms: int = 10000  # a little longer than the doll's own 8 s thinking time, so the doll decides
    # Whisper invents sentences from near-silence (once even a swear word). If the loudest 100 ms of a recording is below
    # this (16-bit RMS), nobody spoke: the turn counts as "not heard" and Whisper is not run. Real speech from the doll's
    # mic measured 2000-4300; the clips Whisper invented text from averaged ~200 over the whole clip. 0 = always transcribe.
    stt_min_speech_rms: float = 600.0
    # After the fixed phrases, the language model also checks each sentence (3 words or more) for worry signs, so the doll
    # answers safely and the parent gets an alert. Adds ~0.2 s per answer (benchmarks/scripts/bench_concern.py).
    worry_check: bool = True
    # Keep the child's voice with each alert (a WAV in alert_audio_dir, deleted with the alert: by the parent, or after
    # 30 days). Ordinary talk is never recorded. False = alerts keep the words only.
    alert_audio: bool = True
    alert_audio_dir: Path = SERVER_DIR / "data" / "alert_audio"
    max_silent_turns: int = 3  # first "take your time", then the question again, then the server sends "idle" and waits for the doll's "start"

    # OFF by default. When on, the last turns (the child's transcript and audio) are kept in memory and the parent app's
    # Debug screen can replay them. Switch it on only while testing the hardware, with your own voice, never with a child.
    debug_trace: bool = False
    pc_speaker: bool = False  # also play the reply on the PC's speakers (demo fallback; start-server.ps1 -PcSpeaker)
    pc_speaker_effect: float = 0.5  # 0 = clean PC voice, 1 = strong "small toy speaker" sound (muffled, faint hiss)

    @model_validator(mode="after")
    def _fill_from_profile(self) -> Settings:
        for name, value in PROFILES[self.model_profile].items():
            if getattr(self, name) is None:
                setattr(self, name, value)
        return self
