from pathlib import Path

import numpy as np
import pytest

from doll_server.core import audio
from doll_server.core.endpointing import FRAME_MS, EndOfSpeechDetector

RATE = audio.SAMPLE_RATE
SAMPLES = Path(__file__).resolve().parents[1] / "samples"


def pcm(seconds: float, amplitude: float = 0.0, seed: int = 0) -> bytes:
    """Noise of a given RMS amplitude (0 = digital silence)."""
    rng = np.random.default_rng(seed)
    return (rng.standard_normal(int(RATE * seconds)) * amplitude).astype("<i2").tobytes()


def speech(seconds: float) -> bytes:
    return pcm(seconds, amplitude=3000)


def end_time_ms(detector: EndOfSpeechDetector, signal: bytes) -> int | None:
    """Feed 20 ms chunks like the doll does; return when the detector fires (ms)."""
    step = audio.CHUNK_BYTES
    for i in range(0, len(signal), step):
        if detector.feed(signal[i : i + step]):
            return (i + step) * 1000 // (RATE * audio.SAMPLE_WIDTH)
    return None


def test_fires_after_the_silence_that_follows_speech():
    t = end_time_ms(EndOfSpeechDetector(), pcm(0.3) + speech(1.0) + pcm(2.0))
    assert t is not None
    assert 300 + 1000 + 700 - FRAME_MS <= t <= 300 + 1000 + 700 + FRAME_MS


def test_does_not_fire_during_a_short_pause_inside_the_sentence():
    signal = speech(0.8) + pcm(0.4) + speech(0.8) + pcm(1.0)
    t = end_time_ms(EndOfSpeechDetector(), signal)
    assert t is not None and t > 800 + 400 + 800  # waited for the real end


def test_speech_in_the_very_first_frame_is_detected():
    t = end_time_ms(EndOfSpeechDetector(), speech(1.0) + pcm(1.5))
    assert t is not None and t < 2000


def test_a_short_click_is_not_speech():
    detector = EndOfSpeechDetector(no_speech_ms=3000)
    t = end_time_ms(detector, pcm(0.5) + speech(0.06) + pcm(3.0))
    assert not detector.speech_started
    assert t is not None and t >= 3000  # only the "nobody spoke" timeout ended it


def test_nobody_speaking_ends_with_the_no_speech_timeout():
    t = end_time_ms(EndOfSpeechDetector(no_speech_ms=2000), pcm(5.0))
    assert t == 2000


def test_a_constant_room_noise_is_not_taken_for_speech():
    detector = EndOfSpeechDetector(no_speech_ms=3000)
    t = end_time_ms(detector, pcm(4.0, amplitude=150))
    assert not detector.speech_started and t == 3000


def test_speech_is_still_found_in_a_noisy_room():
    noise = pcm(0.4, amplitude=500)
    talk = (np.frombuffer(speech(1.0), "<i2").astype(int) + np.frombuffer(pcm(1.0, 500, 1), "<i2")).astype("<i2").tobytes()
    t = end_time_ms(EndOfSpeechDetector(), noise + talk + pcm(2.0, amplitude=500, seed=2))
    assert t is not None and 400 + 1000 + 700 - 40 <= t <= 400 + 1000 + 700 + 40


def test_the_maximum_length_is_enforced():
    t = end_time_ms(EndOfSpeechDetector(max_ms=5000), speech(10.0))
    assert t == 5000


def test_odd_sized_chunks_give_the_same_answer():
    signal = pcm(0.2) + speech(1.0) + pcm(1.5)
    d = EndOfSpeechDetector()
    fired_at = None
    for i in range(0, len(signal), 1000):  # 1000 bytes is not a whole number of frames
        if d.feed(signal[i : i + 1000]):
            fired_at = (i + 1000) * 1000 // (RATE * 2)
            break
    reference = end_time_ms(EndOfSpeechDetector(), signal)
    assert fired_at is not None and abs(fired_at - reference) <= 40


@pytest.mark.skipif(not (SAMPLES / "q01.wav").exists(), reason="sample audio not generated")
@pytest.mark.parametrize("n", [1, 5, 8, 12, 20])
def test_real_spoken_questions_end_shortly_after_they_finish(n):
    question, _ = audio.wav_to_pcm16((SAMPLES / f"q{n:02d}.wav").read_bytes())
    length_ms = len(question) * 1000 // (RATE * 2)
    t = end_time_ms(EndOfSpeechDetector(), pcm(0.3) + question + pcm(2.0))
    assert t is not None
    assert length_ms + 300 <= t <= length_ms + 300 + 700 + 100  # never cuts the child off
