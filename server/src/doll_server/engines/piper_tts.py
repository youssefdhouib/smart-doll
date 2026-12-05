"""TextToSpeech implemented with Piper (neural voice, runs in real time on a CPU)."""

from __future__ import annotations

import re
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

    def __init__(self, tts, words: dict[str, str]) -> None:
        self._tts = tts
        self._patterns = [(re.compile(rf"\b{re.escape(word)}\b", re.IGNORECASE), said) for word, said in words.items() if said]

    @property
    def sample_rate(self) -> int:
        return self._tts.sample_rate

    def synthesize(self, text: str) -> bytes:
        for pattern, said in self._patterns:
            text = pattern.sub(said, text)
        return self._tts.synthesize(text)
