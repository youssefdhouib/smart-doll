"""Make test recordings harder, to see where the doll's speech understanding breaks.

A child-like voice is an adult voice with a higher pitch and higher formants (the resonances of the vocal tract,
which are shorter in a child) and often slower speech. Noise, a quiet microphone and room echo are the other things a doll
meets in a real house.

HONEST LIMIT: a pitch-shifted adult is NOT a child. Children also stumble, slur and answer in unexpected ways, so results
on these voices are optimistic; call them "child-like stress test" in a report, never "children".
All functions take and return 16-bit mono PCM bytes. Randomness is seeded: the same input gives the same output.
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable

import numpy as np

SAMPLE_RATE = 16_000


def _to_float(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, dtype="<i2").astype(np.float64)


def _to_pcm(samples: np.ndarray) -> bytes:
    return np.clip(np.round(samples), -32768, 32767).astype("<i2").tobytes()


def _rms(samples: np.ndarray) -> float:
    return float(np.sqrt(np.mean(samples**2))) if len(samples) else 0.0


def shift_voice(pcm: bytes, pitch: float, tempo: float = 1.0, rate: int = SAMPLE_RATE) -> bytes:
    """Change the pitch (1.3 = 30 % higher, formants move with it) and the speed (0.9 = 10 % slower) with ffmpeg's rubberband."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("ffmpeg is needed to shift the voice")
    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "-",
         "-af", f"rubberband=tempo={tempo:g}:pitch={pitch:g}:formant=shifted", "-f", "s16le", "-ar", str(rate), "-ac", "1", "-"],
        input=pcm, capture_output=True, check=True, timeout=60,
    )  # fmt: skip
    return result.stdout


def add_noise(pcm: bytes, snr_db: float, seed: int = 0) -> bytes:
    """Add pink noise (like a fan or a street: more low than high sound) so that speech is `snr_db` decibels louder than it."""
    speech = _to_float(pcm)
    if not len(speech):
        return pcm
    rng = np.random.default_rng(seed)
    spectrum = np.fft.rfft(rng.standard_normal(len(speech)))
    spectrum[1:] /= np.sqrt(np.arange(1, len(spectrum)))  # 1/f power
    noise = np.fft.irfft(spectrum, n=len(speech))
    noise *= _rms(speech) / (10 ** (snr_db / 20)) / max(_rms(noise), 1e-9)
    return _to_pcm(speech + noise)


def scale_level(pcm: bytes, gain: float) -> bytes:
    """A quieter (gain below 1) or louder microphone."""
    return _to_pcm(_to_float(pcm) * gain)


def add_reverb(pcm: bytes, rt60_s: float = 0.4, wet: float = 0.35, seed: int = 0, rate: int = SAMPLE_RATE) -> bytes:
    """A simple room: the sound keeps ringing for about `rt60_s` seconds (a bare kitchen is around 0.5)."""
    speech = _to_float(pcm)
    if not len(speech):
        return pcm
    rng = np.random.default_rng(seed)
    t = np.arange(int(rate * rt60_s)) / rate
    impulse = rng.standard_normal(len(t)) * np.exp(-6.9 * t / rt60_s)  # -60 dB after rt60
    impulse /= np.sqrt(np.sum(impulse**2))
    size = len(speech) + len(impulse)
    echoed = np.fft.irfft(np.fft.rfft(speech, size) * np.fft.rfft(impulse, size), size)[: len(speech)]
    mixed = (1 - wet) * speech + wet * echoed * (_rms(speech) / max(_rms(echoed), 1e-9))
    return _to_pcm(mixed)


# What the stress test runs, from easy to hard. name -> function that changes a recording.
CONDITIONS: dict[str, Callable[[bytes], bytes]] = {
    "clean (as recorded)": lambda p: p,
    "child-like (pitch x1.3)": lambda p: shift_voice(p, pitch=1.3, tempo=0.95),
    "small child-like (pitch x1.5, slower)": lambda p: shift_voice(p, pitch=1.5, tempo=0.85),
    "noise 20 dB": lambda p: add_noise(p, 20),
    "noise 10 dB": lambda p: add_noise(p, 10),
    "quiet microphone (x0.1)": lambda p: scale_level(p, 0.1),
    "echoing room": lambda p: add_reverb(p),
    "child-like + noise 15 dB + quiet": lambda p: scale_level(add_noise(shift_voice(p, pitch=1.3, tempo=0.95), 15), 0.2),
}
