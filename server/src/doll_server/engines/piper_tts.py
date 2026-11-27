"""TextToSpeech implemented with Piper (neural voice, runs in real time on a CPU)."""

from __future__ import annotations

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
