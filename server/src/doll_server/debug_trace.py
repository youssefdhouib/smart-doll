"""In-memory live pipeline tracer for debugging the voice workflow end-to-end.

Strictly volatile RAM only (bounded deques): nothing here is ever written to SQLite
or disk, preserving the privacy rule that child speech is never persisted.
"""

from __future__ import annotations

import math
import threading
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import numpy as np

from .core.audio import SAMPLE_RATE, duration_s, pcm16_to_wav


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def pcm16_stats(pcm: bytes, sample_rate: int = SAMPLE_RATE) -> dict[str, Any]:
    """Compute byte count, duration, RMS, peak amplitude, and quick quality tag for 16-bit mono PCM."""
    n_bytes = len(pcm)
    if n_bytes < 2:
        return {
            "bytes": n_bytes,
            "duration_s": 0.0,
            "rms": 0.0,
            "peak": 0,
            "level": "empty",
        }
    even = n_bytes & ~1
    samples = np.frombuffer(pcm[:even], dtype="<i2").astype(np.float64)
    rms = float(np.sqrt(np.mean(samples * samples)))
    peak = int(np.max(np.abs(samples)))
    if rms < 120.0:
        level = "silence"
    elif rms < 300.0:
        level = "quiet"
    elif peak >= 31000:
        level = "clipping"
    else:
        level = "good"
    return {
        "bytes": n_bytes,
        "duration_s": round(duration_s(pcm[:even], sample_rate), 2),
        "rms": round(rms, 1),
        "peak": peak,
        "level": level,
    }


def make_test_beep_pcm(sample_rate: int = SAMPLE_RATE) -> bytes:
    """Generate a clean 440 Hz -> 660 Hz -> 880 Hz chime (1.0 s total) as 16 kHz mono int16 PCM."""
    parts: list[np.ndarray] = []
    # Keep amplitude strong (85% full scale); ESP32 applies SPEAKER_DIGITAL_GAIN=0.65f on top.
    amp = 28000.0
    for freq_hz, dur_s in ((440.0, 0.30), (0.0, 0.08), (660.0, 0.30), (0.0, 0.08), (880.0, 0.24)):
        n = int(sample_rate * dur_s)
        if freq_hz <= 0.0:
            parts.append(np.zeros(n, dtype="<i2"))
            continue
        t = np.arange(n, dtype=np.float64) / float(sample_rate)
        wave = amp * np.sin(2.0 * math.pi * freq_hz * t)
        # 5 ms fade in/out to avoid clicks
        fade = min(int(sample_rate * 0.005), n // 4)
        if fade > 0:
            ramp = np.linspace(0.0, 1.0, fade)
            wave[:fade] *= ramp
            wave[-fade:] *= ramp[::-1]
        parts.append(np.clip(wave, -32768, 32767).astype("<i2"))
    return np.concatenate(parts).tobytes()


class DebugTrace:
    """Volatile RAM ring buffer of recent turns, audio snapshots, and ESP32 playback reports."""

    def __init__(self, max_turns: int = 20, max_audio: int = 5, max_events: int = 40, end_of_speech_ms: int = 700) -> None:
        self._end_of_speech_ms = end_of_speech_ms  # the silence the server waits for before it decides you finished (part of the felt delay)
        self._lock = threading.Lock()
        self._next_id = 1
        self._turns: deque[dict[str, Any]] = deque(maxlen=max_turns)
        self._events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self._audio_order: deque[int] = deque()
        self._max_audio = max_audio
        self._input_wav: dict[int, bytes] = {}
        self._reply_wav: dict[int, bytes] = {}
        self._esp32_last: dict[str, Any] | None = None
        self._beep_sender: Callable[[], Awaitable[dict[str, Any]]] | None = None
        self._gain_sender: Callable[[int], Awaitable[dict[str, Any]]] | None = None
        self._speaker_gain_percent: int = 35

    def set_beep_sender(self, sender: Callable[[], Awaitable[dict[str, Any]]] | None) -> None:
        with self._lock:
            self._beep_sender = sender

    def get_beep_sender(self) -> Callable[[], Awaitable[dict[str, Any]]] | None:
        with self._lock:
            return self._beep_sender

    def set_gain_sender(self, sender: Callable[[int], Awaitable[dict[str, Any]]] | None) -> None:
        with self._lock:
            self._gain_sender = sender

    def get_gain_sender(self) -> Callable[[int], Awaitable[dict[str, Any]]] | None:
        with self._lock:
            return self._gain_sender

    def set_speaker_gain_percent(self, percent: int) -> None:
        with self._lock:
            self._speaker_gain_percent = max(5, min(100, int(percent)))

    def add_event(self, kind: str, message: str, detail: dict[str, Any] | None = None) -> None:
        entry: dict[str, Any] = {"at": _now_iso(), "kind": kind, "message": message}
        if detail:
            entry["detail"] = detail
        with self._lock:
            self._events.appendleft(entry)
        print(f"[TRACE] {kind.upper()}: {message}", flush=True)

    def start_turn(self, mode: str, input_pcm: bytes = b"") -> int:
        in_stats = pcm16_stats(input_pcm) if input_pcm else {
            "bytes": 0,
            "duration_s": 0.0,
            "rms": 0.0,
            "peak": 0,
            "level": "none",
        }
        with self._lock:
            turn_id = self._next_id
            self._next_id += 1
            record: dict[str, Any] = {
                "id": turn_id,
                "at": _now_iso(),
                "mode": mode,
                "status": "thinking" if mode == "ws" else "speaking",
                "input": in_stats,
                "whisper": {"transcript": "", "heard": False, "stt_ms": 0.0},
                "llm": {"reply_text": "", "sentences": [], "first_token_ms": 0.0, "llm_ms": 0.0},
                "tts": {
                    "bytes": 0,
                    "duration_s": 0.0,
                    "rms": 0.0,
                    "peak": 0,
                    "ws_frames": 0,
                    "sample_rate": SAMPLE_RATE,
                    "tts_ms": 0.0,
                    "ttfa_ms": 0.0,
                    "total_ms": 0.0,
                },
                "esp32": None,
                "error": None,
                "has_input_audio": False,
                "has_reply_audio": False,
            }
            self._turns.appendleft(record)
            if input_pcm:
                self._store_audio_locked(turn_id, input_wav=pcm16_to_wav(input_pcm, SAMPLE_RATE))
                record["has_input_audio"] = True

        if input_pcm:
            print(
                f"\n================ TURN #{turn_id} ({mode}) ================\n"
                f"  [1/5 MIC UPLINK]  bytes={in_stats['bytes']}  dur={in_stats['duration_s']}s  "
                f"rms={in_stats['rms']}  peak={in_stats['peak']}  level={in_stats['level']}",
                flush=True,
            )
        else:
            print(f"\n================ TURN #{turn_id} ({mode}) ================", flush=True)
        return turn_id

    def finish_turn(
        self,
        turn_id: int,
        *,
        transcript: str,
        heard: bool,
        sentences: list[str],
        reply_text: str,
        reply_pcm: bytes,
        ws_frames: int,
        timings: dict[str, float],
        error: str | None = None,
    ) -> None:
        tts_stats = pcm16_stats(reply_pcm) if reply_pcm else {
            "bytes": 0,
            "duration_s": 0.0,
            "rms": 0.0,
            "peak": 0,
            "level": "empty",
        }
        with self._lock:
            record = self._find_turn_locked(turn_id)
            if record is not None:
                record["status"] = "error" if error else "done"
                record["whisper"] = {
                    "transcript": transcript,
                    "heard": heard,
                    "stt_ms": timings.get("stt_ms", 0.0),
                }
                record["llm"] = {
                    "reply_text": reply_text,
                    "sentences": sentences,
                    "first_token_ms": timings.get("llm_first_token_ms", 0.0),
                    "llm_ms": timings.get("llm_ms", 0.0),
                }
                record["tts"] = {
                    "bytes": tts_stats["bytes"],
                    "duration_s": tts_stats["duration_s"],
                    "rms": tts_stats["rms"],
                    "peak": tts_stats["peak"],
                    "ws_frames": ws_frames,
                    "sample_rate": SAMPLE_RATE,
                    "tts_ms": timings.get("tts_ms", 0.0),
                    "ttfa_ms": timings.get("ttfa_ms", 0.0),
                    "total_ms": timings.get("total_ms", 0.0),
                }
                record["error"] = error
                if reply_pcm:
                    self._store_audio_locked(turn_id, reply_wav=pcm16_to_wav(reply_pcm, SAMPLE_RATE))
                    record["has_reply_audio"] = True

        print(
            f"  [2/5 WHISPER STT] heard={heard}  stt={timings.get('stt_ms', 0.0)}ms  "
            f"transcript={transcript!r}\n"
            f"  [3/5 TUTOR/LLM]   llm={timings.get('llm_ms', 0.0)}ms  reply={reply_text!r}\n"
            f"  [4/5 PIPER->WS]   bytes={tts_stats['bytes']}  dur={tts_stats['duration_s']}s  "
            f"rms={tts_stats['rms']}  peak={tts_stats['peak']}  frames={ws_frames}  "
            f"tts={timings.get('tts_ms', 0.0)}ms  ttfa={timings.get('ttfa_ms', 0.0)}ms",
            flush=True,
        )
        if error:
            print(f"  [ERROR]           {error}", flush=True)

    def record_esp32_report(self, report: dict[str, Any]) -> None:
        """Attach ESP32 downlink playback telemetry to the latest turn and status snapshot."""
        clean = {
            "at": _now_iso(),
            "rx_bytes": int(report.get("rx_bytes", 0)),
            "rx_frames": int(report.get("rx_frames", 0)),
            "rx_peak": int(report.get("rx_peak", 0)),
            "ring_drops": int(report.get("ring_drops", 0)),
            "played_bytes": int(report.get("played_bytes", 0)),
            "i2s_errors": int(report.get("i2s_errors", 0)),
            "last_i2s_err": int(report.get("last_i2s_err", 0)),
            "play_ms": int(report.get("play_ms", 0)),
            "sample_rate": int(report.get("sample_rate", SAMPLE_RATE)),
            "gpio_dout": int(report.get("gpio_dout", 6)),
            "gain": float(report.get("gain", 0.65)),
            "state": str(report.get("state", "")),
        }
        with self._lock:
            self._esp32_last = clean
            if self._turns:
                # Attach to the newest turn that hasn't received an ESP32 playback report yet (or newest overall)
                target = next((t for t in self._turns if t.get("esp32") is None), self._turns[0])
                target["esp32"] = clean
        print(
            f"  [5/5 ESP32 SPK]   rx={clean['rx_bytes']}B ({clean['rx_frames']} frames, peak={clean['rx_peak']})  "
            f"played={clean['played_bytes']}B in {clean['play_ms']}ms  drops={clean['ring_drops']}  "
            f"i2s_err={clean['i2s_errors']} (last={clean['last_i2s_err']})  pin=GPIO{clean['gpio_dout']}  gain={clean['gain']}",
            flush=True,
        )

    def get_audio(self, turn_id: int, kind: str) -> bytes | None:
        with self._lock:
            if kind == "input":
                return self._input_wav.get(turn_id)
            if kind == "reply":
                return self._reply_wav.get(turn_id)
            return None

    def clear(self) -> None:
        with self._lock:
            self._turns.clear()
            self._events.clear()
            self._audio_order.clear()
            self._input_wav.clear()
            self._reply_wav.clear()
            self._esp32_last = None

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "speaker_gain_percent": self._speaker_gain_percent,
                "end_of_speech_ms": self._end_of_speech_ms,
                "esp32": dict(self._esp32_last) if self._esp32_last else None,
                "turns": [dict(t) for t in self._turns],
                "events": [dict(e) for e in self._events],
            }

    def _find_turn_locked(self, turn_id: int) -> dict[str, Any] | None:
        for t in self._turns:
            if t["id"] == turn_id:
                return t
        return None

    def _store_audio_locked(
        self, turn_id: int, *, input_wav: bytes | None = None, reply_wav: bytes | None = None
    ) -> None:
        if turn_id not in self._audio_order:
            self._audio_order.append(turn_id)
        if input_wav is not None:
            self._input_wav[turn_id] = input_wav
        if reply_wav is not None:
            self._reply_wav[turn_id] = reply_wav
        while len(self._audio_order) > self._max_audio:
            old_id = self._audio_order.popleft()
            self._input_wav.pop(old_id, None)
            self._reply_wav.pop(old_id, None)
            old_turn = self._find_turn_locked(old_id)
            if old_turn is not None:
                old_turn["has_input_audio"] = False
                old_turn["has_reply_audio"] = False
