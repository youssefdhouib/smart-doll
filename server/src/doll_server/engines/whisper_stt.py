"""SpeechToText implemented with faster-whisper (CPU, int8 by default)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from ..core.audio import SAMPLE_RATE, pcm16_to_float32, resample_pcm16

# Whisper retries a doubtful clip at higher "temperatures". The default ladder (0.0 ... 1.0, up to six passes)
# made quiet clips take 3 to 7 s in the voice test; one retry keeps the rescue and cuts the worst case to about
# 1.5 s (81 speech samples, normal and quiet: same answers within Whisper's own run-to-run variation).
TEMPERATURES = (0.0, 0.5)
MIN_LOOP_REPEATS = 4  # "okay okay okay okay ..." or "5 5 5 5 ...": Whisper stuck in a loop, not a child talking

_TOKEN = re.compile(r"[\w']+")


def remove_loops(text: str) -> str:
    """Text without Whisper's repetition loops: "" when a loop is most of it (nobody said that), else each loop
    is cut to one copy. A sentence said twice ("X. X.") is kept once."""
    words = _TOKEN.findall(text.lower())
    if not words:
        return text.strip()
    looped = 0
    i = 0
    while i < len(words):
        best = 0
        for size in (1, 2, 3):  # a loop of one, two or three words
            unit = words[i : i + size]
            if len(unit) < size:
                break
            reps = 1
            while words[i + reps * size : i + (reps + 1) * size] == unit:
                reps += 1
            if reps >= MIN_LOOP_REPEATS:
                best = max(best, reps * size)
        if best:
            looped += best
            i += best
        else:
            i += 1
    if looped * 2 > len(words):
        return ""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]
    if len(sentences) > 1 and len({s.lower().rstrip(".!?") for s in sentences}) == 1:
        return sentences[0]
    return text.strip()


class WhisperSTT:
    def __init__(
        self,
        model: str,
        download_root: Path | None = None,
        device: str = "cpu",
        compute_type: str = "int8",
    ) -> None:
        from faster_whisper import WhisperModel

        self._model = WhisperModel(
            model,
            device=device,
            compute_type=compute_type,
            download_root=str(download_root) if download_root else None,
        )
        self._language = "en" if model.endswith(".en") else None

    def transcribe(self, pcm16: bytes, sample_rate: int, hotwords: Sequence[str] = ()) -> str:
        pcm16 = resample_pcm16(pcm16, sample_rate, SAMPLE_RATE)
        segments, _ = self._model.transcribe(
            pcm16_to_float32(pcm16),
            language=self._language,
            beam_size=1,
            temperature=TEMPERATURES,
            vad_filter=True,  # silence -> empty text instead of invented words
            condition_on_previous_text=False,
            hotwords=" ".join(hotwords) or None,
        )
        return remove_loops(" ".join(s.text.strip() for s in segments))
