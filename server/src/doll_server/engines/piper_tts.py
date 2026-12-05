"""TextToSpeech implemented with Piper (neural voice, runs in real time on a CPU)."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from pathlib import Path


class PiperTTS:
    def __init__(self, voice_path: Path) -> None:
        from piper import PiperVoice

        if not voice_path.exists():
            raise FileNotFoundError(
                f"Piper voice not found: {voice_path}. Run: python scripts/download_models.py"
            )
        self._voice = PiperVoice.load(voice_path)

    @property
    def sample_rate(self) -> int:
        return self._voice.config.sample_rate

    def synthesize(self, text: str) -> bytes:
        return b"".join(chunk.audio_int16_bytes for chunk in self._voice.synthesize(text))


class Pronounce:
    """A TTS that says some words with another spelling (a name Piper reads wrong). The text shown to the
    parent keeps the real spelling: only the sound changes."""

    def __init__(self, tts, words: dict[str, str] | Callable[[], dict[str, str]]) -> None:
        self._tts = tts
        self._words = words if callable(words) else (lambda: words)  # a function: the parent's profile, read each time
        self._lock = threading.Lock()  # the doll and the parent app ("hear it") may speak at the same moment

    @property
    def sample_rate(self) -> int:
        return self._tts.sample_rate

    def synthesize(self, text: str) -> bytes:
        for word, said in self._words().items():
            if word and said:
                text = re.sub(rf"\b{re.escape(word)}\b", said, text, flags=re.IGNORECASE)
        with self._lock:
            return self._tts.synthesize(text)
