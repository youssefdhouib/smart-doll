import io
import wave

import numpy as np
import pytest

from doll_server.core import audio


def tone(rate: int, seconds: float = 0.5, freq: float = 440.0) -> bytes:
    t = np.arange(int(rate * seconds)) / rate
    return (np.sin(2 * np.pi * freq * t) * 12000).astype("<i2").tobytes()


def wav(channels: int, width: int, rate: int, frames: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(frames)
    return buf.getvalue()


def test_chunk_size_matches_the_protocol():
    assert audio.CHUNK_BYTES == 640  # 20 ms at 16 kHz, 16-bit mono (docs/protocol.md)


def test_wav_round_trip_keeps_samples_and_rate():
    pcm = tone(16_000)
    out, rate = audio.wav_to_pcm16(audio.pcm16_to_wav(pcm, 16_000))
    assert (out, rate) == (pcm, 16_000)


def test_stereo_is_mixed_down_to_mono():
    left = np.full(100, 1000, dtype="<i2")
    right = np.full(100, 3000, dtype="<i2")
    stereo = np.column_stack([left, right]).tobytes()
    out, _ = audio.wav_to_pcm16(wav(2, 2, 16_000, stereo))
    assert np.frombuffer(out, dtype="<i2").tolist() == [2000] * 100


@pytest.mark.parametrize("bad", [b"", b"not a wav", b"RIFF\x00\x00\x00\x00WAVE"])
def test_invalid_wav_raises_audio_error(bad):
    with pytest.raises(audio.AudioError):
        audio.wav_to_pcm16(bad)


def test_8_bit_wav_is_rejected():
    with pytest.raises(audio.AudioError, match="16-bit"):
        audio.wav_to_pcm16(wav(1, 1, 16_000, b"\x80" * 100))


def test_resample_changes_length_proportionally():
    pcm = tone(48_000, seconds=1.0)
    out = audio.resample_pcm16(pcm, 48_000, 16_000)
    assert len(out) == 16_000 * 2
    assert audio.resample_pcm16(pcm, 48_000, 48_000) == pcm
    assert audio.resample_pcm16(b"", 8_000, 16_000) == b""


def test_resample_keeps_the_pitch():
    out = np.frombuffer(audio.resample_pcm16(tone(48_000, 1.0, 440.0), 48_000, 16_000), dtype="<i2")
    spectrum = np.abs(np.fft.rfft(out))
    assert round(np.argmax(spectrum) * 16_000 / len(out)) == 440


def test_duration():
    assert audio.duration_s(b"\x00\x00" * 16_000, 16_000) == 1.0
