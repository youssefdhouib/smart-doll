"""Fake engines for tests: instant, deterministic, no models needed."""

from __future__ import annotations

from collections.abc import Iterator


class FakeSTT:
    def __init__(self, text: str = "what is two plus three") -> None:
        self.text = text
        self.calls: list[tuple[int, int]] = []

    def transcribe(self, pcm16: bytes, sample_rate: int) -> str:
        self.calls.append((len(pcm16), sample_rate))
        return self.text


class FakeLLM:
    def __init__(self, pieces: list[str] | None = None) -> None:
        self.pieces = pieces if pieces is not None else ["Two plus ", "three is ", "five."]
        self.prompts: list[tuple[str, str]] = []

    def stream(self, system_prompt: str, user_text: str) -> Iterator[str]:
        self.prompts.append((system_prompt, user_text))
        yield from self.pieces


class FakeTTS:
    sample_rate = 22_050

    def __init__(self) -> None:
        self.spoken: list[str] = []

    def synthesize(self, text: str) -> bytes:
        self.spoken.append(text)
        return b"\x01\x00" * 100
