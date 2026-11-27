import shutil

import numpy as np
import pytest

from doll_server.tools import augment

RATE = augment.SAMPLE_RATE
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


def tone(freq: float, seconds: float = 1.0, amplitude: float = 8000) -> bytes:
    t = np.arange(int(RATE * seconds)) / RATE
    return (np.sin(2 * np.pi * freq * t) * amplitude).astype("<i2").tobytes()


def dominant_hz(pcm: bytes) -> float:
    samples = np.frombuffer(pcm, dtype="<i2").astype(float)
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples))))
    return float(np.argmax(spectrum) * RATE / len(samples))


def rms(pcm: bytes) -> float:
    return float(np.sqrt(np.mean(np.frombuffer(pcm, dtype="<i2").astype(float) ** 2)))


# ---- pitch and speed --------------------------------------------------------------------------


@needs_ffmpeg
def test_the_pitch_goes_up_by_the_requested_ratio():
    shifted = augment.shift_voice(tone(200), pitch=1.3)
    assert dominant_hz(shifted) == pytest.approx(260, abs=8)


@needs_ffmpeg
def test_the_speed_changes_the_length_but_not_the_pitch():
    slower = augment.shift_voice(tone(200, 2.0), pitch=1.0, tempo=0.8)
    assert len(slower) / 2 / RATE == pytest.approx(2.0 / 0.8, rel=0.06)
    assert dominant_hz(slower) == pytest.approx(200, abs=8)


@needs_ffmpeg
def test_a_shifted_recording_is_still_16_bit_mono_pcm():
    out = augment.shift_voice(tone(300), pitch=1.5, tempo=0.85)
    assert len(out) % 2 == 0 and len(out) > 0


# ---- noise ------------------------------------------------------------------------------------


@pytest.mark.parametrize("snr", [20.0, 10.0, 0.0])
def test_the_noise_level_matches_the_requested_signal_to_noise_ratio(snr):
    clean = tone(300)
    noisy = augment.add_noise(clean, snr)
    noise = np.frombuffer(noisy, dtype="<i2").astype(float) - np.frombuffer(clean, dtype="<i2").astype(float)
    measured = 20 * np.log10(rms(clean) / np.sqrt(np.mean(noise**2)))
    assert measured == pytest.approx(snr, abs=0.6)


def test_noise_is_repeatable_and_a_new_seed_gives_other_noise():
    clean = tone(300)
    assert augment.add_noise(clean, 15, seed=1) == augment.add_noise(clean, 15, seed=1)
    assert augment.add_noise(clean, 15, seed=1) != augment.add_noise(clean, 15, seed=2)


def test_the_noise_is_pink_more_low_sound_than_high():
    clean = tone(3000, 2.0)  # look at the noise part only: what was added to the tone
    noise = np.frombuffer(augment.add_noise(clean, 10), dtype="<i2").astype(float) - np.frombuffer(clean, dtype="<i2").astype(float)
    spectrum = np.abs(np.fft.rfft(noise)) ** 2
    low, high = spectrum[: len(spectrum) // 8].mean(), spectrum[len(spectrum) // 2 :].mean()
    assert low > 3 * high


def test_silence_stays_silence_and_empty_input_is_safe():
    assert augment.add_noise(b"", 10) == b"" and augment.add_reverb(b"") == b""
    assert rms(augment.add_noise(bytes(2000), 10)) == 0.0  # nothing to scale the noise to


# ---- level and room ------------------------------------------------------------------------------


def test_a_quieter_microphone_scales_the_level():
    assert rms(augment.scale_level(tone(300), 0.1)) == pytest.approx(rms(tone(300)) * 0.1, rel=0.02)


def test_a_louder_microphone_clips_instead_of_wrapping_around():
    loud = np.frombuffer(augment.scale_level(tone(300, amplitude=30000), 3.0), dtype="<i2")
    assert loud.max() == 32767 and loud.min() == -32768


def test_the_room_keeps_ringing_after_the_sound_stops():
    burst = tone(500, 0.2) + bytes(2 * RATE)  # 0.2 s of sound then 1 s of silence
    echoed = np.frombuffer(augment.add_reverb(burst, rt60_s=0.5), dtype="<i2").astype(float)
    tail = echoed[int(0.3 * RATE) : int(0.5 * RATE)]
    assert np.sqrt(np.mean(tail**2)) > 50 and len(echoed) == len(burst) // 2


def test_the_room_keeps_the_overall_loudness_similar():
    before, after = tone(300, 2.0), augment.add_reverb(tone(300, 2.0))
    assert 0.5 < rms(after) / rms(before) < 1.5


# ---- the conditions used by the stress test ---------------------------------------------------------


def test_the_stress_test_starts_with_the_unchanged_recording_and_gets_harder():
    names = list(augment.CONDITIONS)
    assert names[0].startswith("clean") and len(names) == 8
    speech = tone(300)
    assert augment.CONDITIONS[names[0]](speech) == speech


@needs_ffmpeg
def test_every_condition_returns_audio_of_the_same_kind():
    speech = tone(250, 1.5)
    for name, make in augment.CONDITIONS.items():
        out = make(speech)
        assert isinstance(out, bytes) and len(out) % 2 == 0 and len(out) > RATE, name
