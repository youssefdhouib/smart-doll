"""Audio helpers. The whole system uses ONE format: 16 kHz, 16-bit signed little-endian, mono PCM.

Pure functions: bytes in, bytes out. No model or web library is imported here.
"""

from __future__ import annotations

import io
import wave

import numpy as np

SAMPLE_RATE = 16_000
SAMPLE_WIDTH = 2  # bytes per sample (16-bit)
CHUNK_MS = 20
CHUNK_BYTES = SAMPLE_RATE * CHUNK_MS // 1000 * SAMPLE_WIDTH  # 640


class AudioError(ValueError):
    """The audio could not be understood (bad WAV, wrong sample width, empty...)."""


def pcm16_to_wav(pcm: bytes, sample_rate: int = SAMPLE_RATE) -> bytes:
    """Wrap raw mono 16-bit PCM into a WAV file."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(SAMPLE_WIDTH)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return buf.getvalue()


def wav_to_pcm16(wav_bytes: bytes) -> tuple[bytes, int]:
    """Read a WAV file and return (mono 16-bit PCM, sample_rate). Stereo is mixed down."""
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as w:
            channels = w.getnchannels()
            width = w.getsampwidth()
            rate = w.getframerate()
            frames = w.readframes(w.getnframes())
    except (wave.Error, EOFError) as exc:
        raise AudioError(f"not a valid WAV file: {exc}") from exc

    if width != SAMPLE_WIDTH:
        raise AudioError(f"WAV must be 16-bit, got {width * 8}-bit")
    if channels == 2:
        samples = np.frombuffer(frames, dtype="<i2").reshape(-1, 2)
        frames = samples.mean(axis=1).astype("<i2").tobytes()
    elif channels != 1:
        raise AudioError(f"WAV must be mono or stereo, got {channels} channels")
    return frames, rate


def resample_pcm16(pcm: bytes, src_rate: int, dst_rate: int = SAMPLE_RATE) -> bytes:
    """Resample mono 16-bit PCM with linear interpolation (enough for speech)."""
    if src_rate == dst_rate or not pcm:
        return pcm
    src = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    n_out = int(round(len(src) * dst_rate / src_rate))
    x_old = np.linspace(0.0, 1.0, num=len(src), endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=n_out, endpoint=False)
    out = np.interp(x_new, x_old, src)
    return np.clip(out, -32768, 32767).astype("<i2").tobytes()


def duration_s(pcm: bytes, sample_rate: int = SAMPLE_RATE) -> float:
    return len(pcm) / (SAMPLE_WIDTH * sample_rate)


def pcm16_to_float32(pcm: bytes) -> np.ndarray:
    """16-bit PCM -> float32 in [-1, 1], the input format of most speech models."""
    return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
