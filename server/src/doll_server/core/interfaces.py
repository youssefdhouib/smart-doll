"""Contracts every engine must follow. The core depends on these, never on a real model."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Protocol


class SpeechToText(Protocol):
    def transcribe(self, pcm16: bytes, sample_rate: int, hotwords: Sequence[str] = ()) -> str:
        """Turn 16-bit mono PCM audio into text.

        hotwords are words the child is likely to say (the answers to the current question):
        the engine leans towards them, which fixes most mistakes on one-word answers.
        """
        ...


class LanguageModel(Protocol):
    def stream(self, system_prompt: str, user_text: str) -> Iterator[str]:
        """Yield the reply piece by piece (tokens or words) as it is generated."""
        ...


class Responder(Protocol):
    """Decides WHAT the doll says after the child spoke (free chat, or the tutor's lesson)."""

    def reply(self, transcript: str) -> Iterator[str]:
        """The answer as pieces of text, in the order they will be spoken."""
        ...

    def not_heard(self) -> str:
        """What to say when the child said nothing understandable."""
        ...

    def opening(self) -> Iterator[str]:
        """What the doll says on its own when a conversation starts (nothing for free chat)."""
        ...

    def expected_answers(self) -> Sequence[str]:
        """Words the child is likely to say next (to help the speech recognition); may be empty."""
        ...

    def reset(self) -> None:
        """A new conversation starts (the doll woke up again)."""
        ...


class TextToSpeech(Protocol):
    @property
    def sample_rate(self) -> int: ...

    def synthesize(self, text: str) -> bytes:
        """Turn one sentence of text into 16-bit mono PCM audio."""
        ...
