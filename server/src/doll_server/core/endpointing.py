"""Decides when the child has finished speaking, from the audio stream alone (energy based).

Pure numpy, no model. It adapts to the room: the noise level is learned from the quiet frames,
and speech must be clearly louder than both that noise and a fixed minimum.
"""

from __future__ import annotations

import numpy as np

from .audio import SAMPLE_RATE, SAMPLE_WIDTH

FRAME_MS = 20


class EndOfSpeechDetector:
    def __init__(
        self,
        min_rms: float = 300.0,
        speech_ms: int = 200,
        end_silence_ms: int = 700,
        no_speech_ms: int = 8_000,
        max_ms: int = 30_000,
    ) -> None:
        self._min_rms = min_rms
        self._speech_frames = speech_ms // FRAME_MS
        self._end_frames = end_silence_ms // FRAME_MS
        self._no_speech_frames = no_speech_ms // FRAME_MS
        self._max_frames = max_ms // FRAME_MS
        self._frame_bytes = SAMPLE_RATE * FRAME_MS // 1000 * SAMPLE_WIDTH
        self.reset()

    def reset(self) -> None:
        self._pending = b""
        self._frames = 0
        self._noise = 0.0  # learned background level (RMS)
        self._loud_run = 0
        self._quiet_run = 0
        self._started = False

    @property
    def speech_started(self) -> bool:
        return self._started

    def feed(self, pcm: bytes) -> bool:
        """Add audio; return True when the utterance is over (or a time limit was reached)."""
        self._pending += pcm
        while len(self._pending) >= self._frame_bytes:
            frame, self._pending = self._pending[: self._frame_bytes], self._pending[self._frame_bytes :]
            if self._step(_rms(frame)):
                return True
        return False

    def _step(self, rms: float) -> bool:
        self._frames += 1
        if self._frames == 1:
            # The child may already be speaking in frame 1: never learn speech as "noise".
            self._noise = min(rms, self._min_rms)
        threshold = max(self._min_rms, self._noise * 3.0)

        if rms > threshold:
            self._loud_run += 1
            self._quiet_run = 0
            if self._loud_run >= self._speech_frames:
                self._started = True
        else:
            self._loud_run = 0
            self._quiet_run += 1
            if not self._started:
                self._noise = 0.95 * self._noise + 0.05 * rms  # learn the room only while quiet

        if self._started and self._quiet_run >= self._end_frames:
            return True
        if not self._started and self._frames >= self._no_speech_frames:
            return True  # nobody spoke: let the turn run, the doll will ask to repeat
        return self._frames >= self._max_frames


def _rms(frame: bytes) -> float:
    samples = np.frombuffer(frame, dtype="<i2").astype(np.float32)
    return float(np.sqrt(np.mean(samples * samples)))
