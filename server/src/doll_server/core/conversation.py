"""One conversation turn: audio -> text -> reply -> audio, with a timing for every step.

Depends only on the interfaces in core/interfaces.py, so it runs with fake engines in tests.
"""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field

from .interfaces import LanguageModel, SpeechToText, TextToSpeech

DEFAULT_SYSTEM_PROMPT = (
    "You are a friendly talking doll who helps a child aged 6 to 9 learn. "
    "Answer in one or two short, simple sentences. "
    "Never use lists, symbols, emojis or markdown, because your answer is read aloud."
)

# Everything the voice cannot pronounce well: markdown, emojis, brackets, code marks.
_UNSPEAKABLE = re.compile(r"[*_#`~<>|\\\[\]{}^]|[\U0001F000-\U0001FAFF☀-➿]")


def clean_for_speech(text: str) -> str:
    """Remove characters a speech engine reads badly and tidy the spaces."""
    return re.sub(r"\s+", " ", _UNSPEAKABLE.sub("", text)).strip()


@dataclass
class Timings:
    """Milliseconds spent in each step of one turn (used for the benchmarks)."""

    stt_ms: float = 0.0
    llm_first_token_ms: float = 0.0
    llm_ms: float = 0.0
    tts_ms: float = 0.0
    total_ms: float = 0.0

    def as_dict(self) -> dict[str, float]:
        return {k: round(v, 1) for k, v in asdict(self).items()}


@dataclass
class TurnResult:
    transcript: str
    reply_text: str
    audio: bytes  # 16-bit mono PCM
    sample_rate: int
    timings: Timings = field(default_factory=Timings)


class Conversation:
    def __init__(
        self,
        stt: SpeechToText,
        llm: LanguageModel,
        tts: TextToSpeech,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    ) -> None:
        self._stt = stt
        self._llm = llm
        self._tts = tts
        self._system_prompt = system_prompt

    def respond(self, pcm: bytes, sample_rate: int) -> TurnResult:
        """Run one full turn on a finished recording."""
        t = Timings()
        start = time.perf_counter()

        transcript = self._stt.transcribe(pcm, sample_rate).strip()
        t.stt_ms = _ms_since(start)

        if not transcript:
            # Nothing understood: do not waste a model call, ask the child to repeat.
            reply_text = "I did not hear you. Can you say it again?"
        else:
            llm_start = time.perf_counter()
            pieces: list[str] = []
            for piece in self._llm.stream(self._system_prompt, transcript):
                if not pieces:
                    t.llm_first_token_ms = _ms_since(llm_start)
                pieces.append(piece)
            t.llm_ms = _ms_since(llm_start)
            reply_text = clean_for_speech("".join(pieces))
            if not reply_text:
                reply_text = "Hmm, let me think about that again."

        tts_start = time.perf_counter()
        audio = self._tts.synthesize(reply_text)
        t.tts_ms = _ms_since(tts_start)
        t.total_ms = _ms_since(start)

        return TurnResult(transcript, reply_text, audio, self._tts.sample_rate, t)


def _ms_since(start: float) -> float:
    return (time.perf_counter() - start) * 1000.0
