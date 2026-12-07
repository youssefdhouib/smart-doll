"""Optional: also play the doll's spoken reply on the PC's own speakers (PC_SPEAKER=true).

A fallback for demos when the doll's speaker or amplifier is not working: the doll still
listens with its microphone, and the PC says the answer. Windows only (winsound, no extra
package). Sentences play in order on one background thread, as they are synthesised.
"""

from __future__ import annotations

import io
import logging
import queue
import threading
import wave

log = logging.getLogger("doll_server.pc_speaker")


def small_speaker_effect(pcm: bytes, sample_rate: int, amount: float = 0.5, seed: int | None = None) -> bytes:
    """Make a clean voice sound like it comes from a small toy speaker.

    amount 0 = unchanged, 1 = strong. The effect keeps the voice band (cuts deep bass and
    bright treble, like a phone or toy speaker), adds a soft crunch and a faint hiss.
    """
    import numpy as np

    amount = max(0.0, min(1.0, amount))
    x = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    if amount == 0.0 or x.size < 64:
        return pcm

    # 1. Band-pass in the frequency domain, with smooth edges so it does not ring.
    low_hz = 120.0 + 330.0 * amount       # 285 Hz at 0.5: the small cone has no bass
    high_hz = 7000.0 - 4000.0 * amount    # 5 kHz at 0.5: and little treble (muffled)
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(x.size, 1.0 / sample_rate)
    hp = 1.0 / (1.0 + (low_hz / np.maximum(f, 1.0)) ** 4)
    lp = 1.0 / (1.0 + (f / high_hz) ** 4)
    mid_bump = 1.0 + 0.6 * amount * np.exp(-(((f - 1800.0) / 700.0) ** 2))  # boxy "plastic" resonance
    y = np.fft.irfft(spec * hp * lp * mid_bump, n=x.size)

    # 2. Soft saturation: a small amplifier pushed a little.
    drive = 1.0 + 2.5 * amount
    y = np.tanh(y * drive) / np.tanh(drive)

    # 3. A faint hiss, quieter than the voice by about 40 dB, only while the voice is there.
    rng = np.random.default_rng(seed)
    level = np.sqrt(np.mean(y**2)) if y.size else 0.0
    y = y + rng.normal(0.0, level * 0.012 * amount, y.size)

    peak = float(np.max(np.abs(y))) or 1.0
    y = y * min(1.0, 0.89 / peak) if peak > 0.89 else y
    return (np.clip(y, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


class PcSpeaker:
    def __init__(self, sample_rate: int, effect_amount: float = 0.0) -> None:
        import winsound  # Windows only; fails early and clearly elsewhere

        self._winsound = winsound
        self._effect_amount = effect_amount
        self._sample_rate = sample_rate
        self._queue: queue.Queue[bytes] = queue.Queue()
        self._idle = threading.Event()
        self._idle.set()
        self._pending = 0
        self._lock = threading.Lock()
        threading.Thread(target=self._run, name="pc-speaker", daemon=True).start()

    def play(self, pcm: bytes) -> None:
        """Queue 16-bit mono PCM to play after what is already queued."""
        if not pcm:
            return
        with self._lock:
            self._pending += 1
            self._idle.clear()
        self._queue.put(pcm)

    def wait_idle(self, timeout: float = 60.0) -> None:
        """Block until everything queued has been played (so the doll's mic does not hear it)."""
        self._idle.wait(timeout)

    def _wav(self, pcm: bytes) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self._sample_rate)
            w.writeframes(pcm)
        return buf.getvalue()

    def _run(self) -> None:
        while True:
            pcm = self._queue.get()
            try:
                if self._effect_amount > 0:
                    pcm = small_speaker_effect(pcm, self._sample_rate, self._effect_amount)
                self._winsound.PlaySound(self._wav(pcm), self._winsound.SND_MEMORY)
            except Exception:  # never let a sound error stop the conversation
                log.exception("PC speaker playback failed")
            finally:
                with self._lock:
                    self._pending -= 1
                    if self._pending == 0:
                        self._idle.set()
