"""One conversation turn: audio -> text -> reply -> audio, with a timing for every step.

Two modes share the same engines:
- respond(): Phase 1, the whole reply is made before anything is returned (the benchmark baseline).
- stream():  Phase 2, the reply is spoken sentence by sentence while the model is still writing.

Depends only on the interfaces in core/interfaces.py, so it runs with fake engines in tests.
All audio leaves this module as 16 kHz mono 16-bit PCM (the protocol format).
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field

from .audio import SAMPLE_RATE, resample_pcm16
from .interfaces import LanguageModel, SpeechToText, TextToSpeech
from .sentences import SentenceSplitter

DEFAULT_SYSTEM_PROMPT = (
    "You are a friendly talking doll who helps a child aged 6 to 9 learn. "
    "Answer in one or two short, simple sentences. "
    "Never use lists, symbols, emojis or markdown, because your answer is read aloud."
)
NOT_HEARD = "I did not hear you. Can you say it again?"
NO_ANSWER = "Hmm, let me think about that again."

# Everything the voice cannot pronounce well: markdown, emojis, brackets, code marks.
_UNSPEAKABLE = re.compile(r"[*_#`~<>|\\\[\]{}^]|[\U0001F000-\U0001FAFF☀-➿]")


def clean_for_speech(text: str) -> str:
    """Remove characters a speech engine reads badly, tidy the spaces and any stray leading dots."""
    return re.sub(r"\s+", " ", _UNSPEAKABLE.sub("", text)).strip().lstrip(".,;:!? ")


@dataclass
class Timings:
    """Milliseconds spent in each step of one turn (used for the benchmarks).

    ttfa_ms = time to first audio: from the end of the child's speech to the first sound of the
    reply being ready. In batch mode it equals total_ms; streaming is what makes it smaller.
    """

    stt_ms: float = 0.0
    llm_first_token_ms: float = 0.0
    llm_ms: float = 0.0
    tts_ms: float = 0.0
    ttfa_ms: float = 0.0
    total_ms: float = 0.0

    def as_dict(self) -> dict[str, float]:
        return {k: round(v, 1) for k, v in asdict(self).items()}


@dataclass
class TurnResult:
    transcript: str
    reply_text: str
    audio: bytes  # 16 kHz mono 16-bit PCM
    sample_rate: int
    timings: Timings = field(default_factory=Timings)


@dataclass
class Sentence:
    text: str
    audio: bytes  # 16 kHz mono 16-bit PCM


@dataclass
class StreamedTurn:
    """Iterate it to get the spoken sentences; transcript and timings fill in as it runs."""

    transcript: str = ""
    spoken_text: str = ""
    timings: Timings = field(default_factory=Timings)
    _sentences: Iterator[Sentence] = field(default_factory=lambda: iter(()), repr=False)

    def __iter__(self) -> Iterator[Sentence]:
        return self._sentences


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
        self._lock = threading.Lock()  # one doll, one model: never run two turns at once

    # ---- Phase 1: whole reply at once ---------------------------------------------------

    def respond(self, pcm: bytes, sample_rate: int) -> TurnResult:
        """Run one full turn on a finished recording."""
        with self._lock:
            t = Timings()
            start = time.perf_counter()

            transcript = self._stt.transcribe(pcm, sample_rate).strip()
            t.stt_ms = _ms_since(start)

            if not transcript:
                reply_text = NOT_HEARD  # nothing understood: do not waste a model call
            else:
                llm_start = time.perf_counter()
                pieces: list[str] = []
                for piece in self._llm.stream(self._system_prompt, transcript):
                    if not pieces:
                        t.llm_first_token_ms = _ms_since(llm_start)
                    pieces.append(piece)
                t.llm_ms = _ms_since(llm_start)
                reply_text = clean_for_speech("".join(pieces)) or NO_ANSWER

            audio = self._speak(reply_text, t)
            t.ttfa_ms = t.total_ms = _ms_since(start)
            return TurnResult(transcript, reply_text, audio, SAMPLE_RATE, t)

    # ---- Phase 2: sentence by sentence --------------------------------------------------

    def stream(self, pcm: bytes, sample_rate: int) -> StreamedTurn:
        """Start a turn; the work happens as the returned turn is iterated."""
        turn = StreamedTurn()
        turn._sentences = self._run_stream(turn, pcm, sample_rate)
        return turn

    def _run_stream(self, turn: StreamedTurn, pcm: bytes, sample_rate: int) -> Iterator[Sentence]:
        t = turn.timings
        with self._lock:
            start = time.perf_counter()
            turn.transcript = self._stt.transcribe(pcm, sample_rate).strip()
            t.stt_ms = _ms_since(start)

            texts = self._reply_sentences(turn.transcript, t) if turn.transcript else iter([NOT_HEARD])
            for text in texts:
                audio = self._speak(text, t)
                turn.spoken_text = f"{turn.spoken_text} {text}".strip()
                if not t.ttfa_ms:
                    t.ttfa_ms = _ms_since(start)
                yield Sentence(text, audio)
            t.total_ms = _ms_since(start)

    def _reply_sentences(self, transcript: str, t: Timings) -> Iterator[str]:
        """Cleaned sentences of the model's answer, released as soon as each one is complete."""
        splitter = SentenceSplitter()
        llm_start = time.perf_counter()
        first = True
        spoke = False
        for piece in self._llm.stream(self._system_prompt, transcript):
            if first:
                t.llm_first_token_ms = _ms_since(llm_start)
                first = False
            for sentence in splitter.feed(piece):
                if text := clean_for_speech(sentence):
                    spoke = True
                    yield text
        t.llm_ms = _ms_since(llm_start)
        if (rest := splitter.flush()) and (text := clean_for_speech(rest)):
            spoke = True
            yield text
        if not spoke:
            yield NO_ANSWER

    # ---- shared -------------------------------------------------------------------------

    def _speak(self, text: str, t: Timings) -> bytes:
        start = time.perf_counter()
        audio = resample_pcm16(self._tts.synthesize(text), self._tts.sample_rate, SAMPLE_RATE)
        t.tts_ms += _ms_since(start)
        return audio


def _ms_since(start: float) -> float:
    return (time.perf_counter() - start) * 1000.0
