import itertools
import shutil
import wave

import numpy as np
import pytest

from doll_server.core.audio import SAMPLE_RATE, pcm16_to_wav
from doll_server.tools import split_audio
from doll_server.tools.split_audio import (
    SplitError,
    alignment_score,
    decode_audio,
    find_clips,
    split_into,
)

RATE = SAMPLE_RATE


def word(seconds: float, amplitude: float = 6000, freq: float = 300) -> np.ndarray:
    t = np.arange(int(RATE * seconds)) / RATE
    return np.sin(2 * np.pi * freq * t) * amplitude * np.hanning(len(t) + 2)[1:-1] ** 0.3


def silence(seconds: float, hiss: float = 8) -> np.ndarray:
    return np.random.default_rng(3).standard_normal(int(RATE * seconds)) * hiss  # a little room noise, never perfect silence


def build(parts: list[np.ndarray]) -> bytes:
    return np.concatenate(parts).astype("<i2").tobytes()


def export(durations, gap=2.0, lead=0.5, tail=1.0, amplitudes=None) -> bytes:
    parts = [silence(lead)]
    for i, d in enumerate(durations):
        parts += [word(d, (amplitudes or {}).get(i, 6000), 200 + 15 * i), silence(gap if i < len(durations) - 1 else tail)]
    return build(parts)


# ---- cutting -----------------------------------------------------------------------------------


def test_each_sentence_becomes_one_clip():
    pcm = export([0.4, 1.2, 0.3, 0.9, 2.0, 0.5])
    clips, found = split_into(pcm, 6)
    assert clips is not None and len(clips) == 6 and found[2.0] == 6


def test_the_clips_have_the_right_lengths_with_a_little_air_around_them():
    durations = [0.4, 1.2, 0.8]
    clips, _ = split_into(export(durations), 3)
    for clip, d in zip(clips, durations, strict=True):
        seconds = len(clip) / 2 / RATE
        assert d <= seconds <= d + 0.45  # the speech plus about 0.15 s of air on each side


def test_a_short_pause_inside_a_sentence_does_not_split_it():
    parts = [silence(0.5), word(0.5), silence(0.5), word(0.6), silence(2.0), word(0.7), silence(1.0)]  # "three ... no five" then another sentence
    clips, found = split_into(build(parts), 2)
    assert clips is not None and found[2.0] == 2
    assert len(clips[0]) / 2 / RATE > 1.5  # both halves stayed together


def test_a_very_quiet_word_is_still_found():
    pcm = export([0.5, 0.4, 0.5], amplitudes={1: 400})  # the middle one is 15 times quieter
    clips, _ = split_into(pcm, 3)
    assert clips is not None and len(clips) == 3


def test_a_click_or_tap_is_not_a_clip():
    parts = [silence(0.5), word(0.5), silence(2.0), word(0.03, 9000), silence(2.0), word(0.6), silence(1.0)]
    clips, _ = split_into(build(parts), 2)
    assert clips is not None and len(clips) == 2


def test_clips_never_overlap_and_stay_inside_the_audio():
    pcm = export([0.4, 0.5, 0.6, 0.7], gap=1.3)
    ranges = find_clips(pcm, 1.0)
    assert len(ranges) == 4 and ranges[0][0] >= 0 and ranges[-1][1] <= len(pcm) // 2
    assert all(a[1] <= b[0] for a, b in itertools.pairwise(ranges))


def test_the_safest_setting_is_used_first():
    clips, found = split_into(export([0.4, 0.5, 0.6], gap=2.5), 3)
    assert clips is not None and next(iter(found)) == 2.0 and len(found) == 1  # it stopped at the first one that fits


def test_shorter_pauses_are_tried_when_the_long_ones_do_not_fit():
    clips, found = split_into(export([0.4, 0.5, 0.6, 0.5], gap=0.9), 4)
    assert clips is not None and found[2.0] == 1 and found[0.8] == 4


# ---- refusing to guess ----------------------------------------------------------------------------


def test_when_no_setting_gives_the_expected_count_it_refuses_and_says_what_it_found():
    pcm = export([0.4] * 5, gap=0.3)  # sentences squeezed together: they cannot be told apart
    clips, found = split_into(pcm, 5)
    assert clips is None and set(found) == set(split_audio.SILENCES_S)
    assert all(count != 5 for count in found.values())


def test_a_missing_sentence_is_a_refusal_not_a_misaligned_set():
    clips, found = split_into(export([0.4] * 59), 60)  # the voice skipped one
    assert clips is None and max(found.values()) == 59


def test_a_recording_of_only_silence_gives_nothing():
    clips, found = split_into(build([silence(5)]), 3)
    assert clips is None and set(found.values()) == {0}


def test_empty_audio_is_safe():
    assert find_clips(b"", 1.0) == [] and split_into(b"", 1)[0] is None


# ---- reading files -----------------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")
def test_a_file_at_another_sample_rate_is_converted_to_the_projects_format(tmp_path):
    t = np.arange(44_100) / 44_100
    path = tmp_path / "export.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44_100)
        w.writeframes((np.sin(2 * np.pi * 440 * t) * 8000).astype("<i2").tobytes())
    pcm = decode_audio(path)
    assert len(pcm) / 2 == pytest.approx(RATE, rel=0.01)  # one second at 16 kHz


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")
def test_a_file_that_is_not_audio_is_a_clear_error(tmp_path):
    path = tmp_path / "notes.mp3"
    path.write_text("this is not audio")
    with pytest.raises(SplitError, match="could not read"):
        decode_audio(path)


def test_the_cut_clips_are_valid_wav_files():
    clips, _ = split_into(export([0.4, 0.5]), 2)
    assert all(pcm16_to_wav(c)[:4] == b"RIFF" for c in clips)


# ---- checking that the clips line up with the sentences ------------------------------------------------


SENTENCES = ["five", "the sky is blue", "an elephant is bigger", "I don't know", "water and sun", "the cow says moo"]


def test_clips_that_match_their_own_sentence_score_high():
    assert alignment_score(SENTENCES, SENTENCES) == 1.0
    assert alignment_score(SENTENCES, ["Five.", "The sky is blue!", "An elephant is bigger", "I do not know", "water and sun", "The cow says moo"]) >= 0.8


def test_clips_shifted_by_one_sentence_score_low():
    shifted = SENTENCES[1:] + SENTENCES[:1]  # every clip holds the NEXT sentence: a skipped sentence early on does this
    assert alignment_score(SENTENCES, shifted) == 0.0


def test_clips_heard_as_nothing_are_not_counted_as_matches():
    assert alignment_score(SENTENCES, [""] * 6) == 0.0 and alignment_score([], []) == 0.0


def test_a_misheard_word_can_still_match_its_own_sentence_best():
    assert alignment_score(SENTENCES, ["the sky is blue", "the sky is blue", "an elephant is bigger", "I don't know", "water and sun", "the cow says moo"]) == pytest.approx(5 / 6)
