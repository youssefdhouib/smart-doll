"""LanguageModel implemented with Qwen 2.5 served by Ollama."""

from __future__ import annotations

from collections.abc import Iterator


class OllamaLLM:
    def __init__(
        self,
        model: str,
        host: str = "http://localhost:11434",
        max_tokens: int = 80,
        temperature: float = 0.6,
        keep_alive: str = "30m",
    ) -> None:
        import ollama

        self._client = ollama.Client(host=host)
        self._model = model
        self._options = {"num_predict": max_tokens, "temperature": temperature}
        self._keep_alive = keep_alive

    def stream(self, system_prompt: str, user_text: str) -> Iterator[str]:
        chunks = self._client.chat(
            model=self._model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_text},
            ],
            options=self._options,
            keep_alive=self._keep_alive,
            stream=True,
        )
        for chunk in chunks:
            piece = chunk.message.content
            if piece:
                yield piece
