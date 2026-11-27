"""Cuts the language model's token stream into sentences, so the first one can be spoken early."""

from __future__ import annotations

import re

# A sentence ends at . ! ? (plus closing quotes/brackets) followed by whitespace.
# "2.5" is not a split because no space follows the dot.
_END = re.compile(r"[.!?]+[\"')\]]*\s")
_MIN_LETTERS = 3  # "1. " or "A. " alone is not worth a sentence of its own


class SentenceSplitter:
    def __init__(self) -> None:
        self._buf = ""

    def feed(self, piece: str) -> list[str]:
        """Add a piece of text; return the sentences that are now complete."""
        self._buf += piece
        done: list[str] = []
        start = 0
        for match in _END.finditer(self._buf):
            candidate = self._buf[start : match.end()]
            if len(re.sub(r"\W", "", candidate)) >= _MIN_LETTERS:
                done.append(candidate.strip())
                start = match.end()
        self._buf = self._buf[start:]
        return done

    def flush(self) -> str | None:
        """Return whatever is left at the end of the reply (it may have no final punctuation)."""
        rest, self._buf = self._buf.strip(), ""
        return rest or None
