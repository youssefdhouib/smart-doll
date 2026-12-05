"""One conversation turn: audio -> text -> reply -> audio, with a timing for every step.

Two modes share the same engines:
- respond(): Phase 1, the whole reply is made before anything is returned (the benchmark baseline).
- stream():  Phase 2, the reply is spoken sentence by sentence while the model is still writing.

What the doll SAYS comes from a Responder (free chat or the tutor); this class does the listening,
the cutting into sentences, the safety check and the speaking.
Depends only on the interfaces in core/interfaces.py, so it runs with fake engines in tests.
All audio leaves this module as 16 kHz mono 16-bit PCM (the protocol format).
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict, dataclass, field

import numpy as np

from ..storage.recordings import AlertRecordings
from .audio import SAMPLE_RATE, resample_pcm16
from .interfaces import LanguageModel, Responder, SpeechToText, TextToSpeech
from .responders import DEFAULT_SYSTEM_PROMPT, NOT_HEARD, ChatResponder
from .sentences import SentenceSplitter

__all__ = ["DEFAULT_SYSTEM_PROMPT", "NOT_HEARD", "Conversation", "Sentence", "StreamedTurn", "Timings", "TurnResult"]

NO_ANSWER = "Hmm, let me think about that again."

# Everything the voice cannot pronounce well: markdown, emojis, brackets, code marks.
_UNSPEAKABLE = re.compile(r"[*_#`~<>|\\\[\]{}^]|[\U0001F000-\U0001FAFF☀-➿]")


def clean_for_speech(text: str) -> str:
    """Remove characters a speech engine reads badly, tidy the spaces and any stray leading dots."""
    return re.sub(r"\s+", " ", _UNSPEAKABLE.sub("", text)).strip().lstrip(".,;:!? ")


@dataclass
class Timings:
    """Milliseconds spent in each step of one turn (used for the benchmarks).

    llm_* are the time until the responder produced its first text and its last text (with the tutor
    and templated feedback this is close to zero because no language model is called).
    ttfa_ms = time to first audio: from the end of the child's speech to the first sound of the reply
    being ready. In batch mode it equals total_ms; streaming is what makes it smaller.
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
        llm: LanguageModel | None,
        tts: TextToSpeech,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
        responder: Responder | None = None,
        sentence_filter: Callable[[str], str] | None = None,
        min_speech_rms: float = 0.0,
        recordings: AlertRecordings | None = None,
    ) -> None:
        """min_speech_rms: if even the loudest 100 ms of a recording is quieter than this (16-bit RMS), nobody spoke and
        speech recognition is skipped, because Whisper invents sentences from near-silence. 0 = always transcribe.
        recordings: where the child's voice is kept when a turn raises an alert (None = never kept)."""
        if responder is None and llm is None:
            raise ValueError("give a language model or a responder")
        self._stt = stt
        self._llm = llm
        self._tts = tts
        self._responder = responder or ChatResponder(llm, system_prompt)  # type: ignore[arg-type]
        self._filter = sentence_filter or (lambda sentence: sentence)
        self._min_speech_rms = min_speech_rms
        self.recordings = recordings  # the parent API reads and deletes them
        self._lock = threading.Lock()  # one doll, one model: never run two turns at once

    def _keep_alert_audio(self, pcm: bytes, sample_rate: int) -> None:
        """If this turn raised an alert, keep the child's voice with it (only then)."""
        take = getattr(self._responder, "take_alert_id", None)
        alert_id = take() if take else None
        if alert_id is not None and self.recordings is not None:
            self.recordings.save(alert_id, pcm, sample_rate)

    @property
    def said_goodbye(self) -> bool:
        """The last turn was the child saying goodbye: the doll should go to sleep after speaking."""
        return bool(getattr(self._responder, "said_goodbye", False))

    def warm_up(self) -> None:
        """Run every engine once so the first real turn is not slow (models load on first use)."""
        with self._lock:
            self._stt.transcribe(bytes(SAMPLE_RATE * 2), SAMPLE_RATE)
            if self._llm is not None:
                for _ in self._llm.stream("Answer with one word.", "Hello"):
                    pass
            self._tts.synthesize("Hello.")

    def start_session(self) -> StreamedTurn:
        """The doll woke up: forget the old lesson and speak the opening (a greeting and a first
        question in tutor mode, nothing in free chat). Iterate the result to get the sentences."""
        turn = StreamedTurn()
        turn._sentences = self._run_opening(turn)
        return turn

    def _run_opening(self, turn: StreamedTurn) -> Iterator[Sentence]:
        t = turn.timings
        with self._lock:
            self._responder.reset()
            start = time.perf_counter()
            for text in self._reply_sentences(self._responder.opening(), t, fallback=False):
                audio = self._speak(text, t)
                turn.spoken_text = f"{turn.spoken_text} {text}".strip()
                if not t.ttfa_ms:
                    t.ttfa_ms = _ms_since(start)
                yield Sentence(text, audio)
            t.total_ms = _ms_since(start)

    # ---- Phase 1: whole reply at once ---------------------------------------------------

    def respond(self, pcm: bytes, sample_rate: int) -> TurnResult:
        """Run one full turn on a finished recording."""
        with self._lock:
            t = Timings()
            start = time.perf_counter()

            transcript = self._transcribe(pcm, sample_rate)
            t.stt_ms = _ms_since(start)

            if not transcript:
                reply_text = self._responder.not_heard()  # nothing understood: no model call
            else:
                llm_start = time.perf_counter()
                pieces: list[str] = []
                for piece in self._responder.reply(transcript):
                    if not pieces:
                        t.llm_first_token_ms = _ms_since(llm_start)
                    pieces.append(piece)
                t.llm_ms = _ms_since(llm_start)
                reply_text = self._filter_text(clean_for_speech("".join(pieces))) or NO_ANSWER
            self._keep_alert_audio(pcm, sample_rate)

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
            turn.transcript = self._transcribe(pcm, sample_rate)
            t.stt_ms = _ms_since(start)

            if turn.transcript:
                texts = self._reply_sentences(self._responder.reply(turn.transcript), t)
            else:
                texts = iter([self._responder.not_heard()])
            for text in texts:
                if turn.transcript:  # the alert is recorded with the reply's first words: keep the voice before speaking
                    self._keep_alert_audio(pcm, sample_rate)
                audio = self._speak(text, t)
                turn.spoken_text = f"{turn.spoken_text} {text}".strip()
                if not t.ttfa_ms:
                    t.ttfa_ms = _ms_since(start)
                yield Sentence(text, audio)
            t.total_ms = _ms_since(start)

    def _reply_sentences(self, pieces: Iterable[str], t: Timings, fallback: bool = True) -> Iterator[str]:
        """Cleaned, safe sentences of a reply, released as soon as each one is complete."""
        splitter = SentenceSplitter()
        reply_start = time.perf_counter()
        first = True
        spoke = False
        for piece in pieces:
            if first:
                t.llm_first_token_ms = _ms_since(reply_start)
                first = False
            for sentence in splitter.feed(piece):
                if text := self._filter(clean_for_speech(sentence)):
                    spoke = True
                    yield text
        t.llm_ms = _ms_since(reply_start)
        if (rest := splitter.flush()) and (text := self._filter(clean_for_speech(rest))):
            spoke = True
            yield text
        if fallback and not spoke:
            yield NO_ANSWER

    # ---- shared -------------------------------------------------------------------------

    def _transcribe(self, pcm: bytes, sample_rate: int) -> str:
        """What the child said, or "" when the recording is too quiet to hold any speech."""
        if self._min_speech_rms > 0 and loudest_rms(pcm, sample_rate) < self._min_speech_rms:
            return ""
        return self._stt.transcribe(pcm, sample_rate, self._responder.expected_answers()).strip()

    def _filter_text(self, text: str) -> str:
        """The safety filter, sentence by sentence: one bad sentence must not erase the good ones."""
        splitter = SentenceSplitter()
        sentences = splitter.feed(f"{text} ")
        if rest := splitter.flush():
            sentences.append(rest)
        return " ".join(self._filter(sentence) for sentence in sentences)

    def _speak(self, text: str, t: Timings) -> bytes:
        start = time.perf_counter()
        audio = resample_pcm16(self._tts.synthesize(text), self._tts.sample_rate, SAMPLE_RATE)
        t.tts_ms += _ms_since(start)
        return audio


def loudest_rms(pcm: bytes, sample_rate: int, window_ms: int = 100) -> float:
    """RMS of the loudest window of 16-bit mono PCM (one loud word is enough; a long quiet clip is not)."""
    samples = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype=np.int16).astype(np.float64)
    if samples.size == 0:
        return 0.0
    size = max(1, sample_rate * window_ms // 1000)
    if samples.size < size:
        windows = samples.reshape(1, -1)
    else:
        count = samples.size // size
        windows = samples[: count * size].reshape(count, size)
    return float(np.sqrt((windows * windows).mean(axis=1)).max())


def _ms_since(start: float) -> float:
    return (time.perf_counter() - start) * 1000.0
