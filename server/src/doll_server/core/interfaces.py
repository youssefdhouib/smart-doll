"""Contracts every engine must follow. The core depends on these, never on a real model."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Protocol


class SpeechToText(Protocol):
    def transcribe(self, pcm16: bytes, sample_rate: int) -> str:
        """Turn 16-bit mono PCM audio into text."""
        ...


class LanguageModel(Protocol):
    def stream(self, system_prompt: str, user_text: str) -> Iterator[str]:
        """Yield the reply piece by piece (tokens or words) as it is generated."""
        ...


class TextToSpeech(Protocol):
    @property
    def sample_rate(self) -> int: ...

    def synthesize(self, text: str) -> bytes:
        """Turn one sentence of text into 16-bit mono PCM audio."""
        ...
