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


class PcSpeaker:
    def __init__(self, sample_rate: int) -> None:
        import winsound  # Windows only; fails early and clearly elsewhere

        self._winsound = winsound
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
                self._winsound.PlaySound(self._wav(pcm), self._winsound.SND_MEMORY)
            except Exception:  # never let a sound error stop the conversation
                log.exception("PC speaker playback failed")
            finally:
                with self._lock:
                    self._pending -= 1
                    if self._pending == 0:
                        self._idle.set()
