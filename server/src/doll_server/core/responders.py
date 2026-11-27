"""The simplest responder: free chat, the language model answers whatever the child says (Phases 1 and 2)."""

from __future__ import annotations

from collections.abc import Callable, Iterator

from .interfaces import LanguageModel

DEFAULT_SYSTEM_PROMPT = (
    "You are a friendly talking doll who helps a child aged 6 to 9 learn. "
    "Answer in one or two short, simple sentences. "
    "Never use lists, symbols, emojis or markdown, because your answer is read aloud."
)
NOT_HEARD = "I did not hear you. Can you say it again?"


class ChatResponder:
    def __init__(
        self,
        llm: LanguageModel,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
        guard: Callable[[str], str | None] | None = None,
    ) -> None:
        self._llm = llm
        self._system_prompt = system_prompt
        self._guard = guard  # a fixed, kind reply for worrying sentences: the model is not asked

    def reply(self, transcript: str) -> Iterator[str]:
        if self._guard is not None and (fixed := self._guard(transcript)):
            return iter([fixed])
        return self._llm.stream(self._system_prompt, transcript)

    def not_heard(self) -> str:
        return NOT_HEARD

    def opening(self) -> Iterator[str]:
        return iter(())  # free chat waits for the child to speak first

    def expected_answers(self) -> tuple[str, ...]:
        return ()  # free chat: anything can be said

    def reset(self) -> None:
        pass
