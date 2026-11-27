"""SpeechToText implemented with faster-whisper (CPU, int8 by default)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from ..core.audio import SAMPLE_RATE, pcm16_to_float32, resample_pcm16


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
            vad_filter=True,  # silence -> empty text instead of invented words
            condition_on_previous_text=False,
            hotwords=" ".join(hotwords) or None,
        )
        return " ".join(s.text.strip() for s in segments).strip()
