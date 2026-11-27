import json
from pathlib import Path

import numpy as np
import pytest

from doll_server.tools.voices import (
    MANIFEST_FIELDS,
    build_prompts,
    evaluate,
    ffmpeg_record_command,
    normalize_words,
    read_manifest,
    recording_level,
    word_error_rate,
    write_manifest,
)

LABELLED = json.loads((Path(__file__).resolve().parents[1] / "data" / "labelled_answers.json").read_text(encoding="utf-8"))["rows"]


# ---- prompts --------------------------------------------------------------------------------------


def test_prompts_are_balanced_shuffled_and_numbered():
    prompts = build_prompts(LABELLED, count=60, seed=1)
    assert len(prompts) == 60 and [p.index for p in prompts] == list(range(1, 61))
    assert sum(p.label for p in prompts) == 30
    assert all(p.said.strip() for p in prompts)  # nobody is asked to say nothing
    assert [p.said for p in prompts] != sorted(p.said for p in prompts)


def test_the_same_seed_gives_the_same_prompts_and_another_seed_a_different_order():
    assert build_prompts(LABELLED, 40, seed=3) == build_prompts(LABELLED, 40, seed=3)
    assert build_prompts(LABELLED, 40, seed=3) != build_prompts(LABELLED, 40, seed=4)


def test_asking_for_more_than_exists_just_gives_what_there_is():
    assert len(build_prompts(LABELLED, count=10_000)) <= len(LABELLED)


# ---- manifest --------------------------------------------------------------------------------------


def test_the_manifest_round_trips_and_gives_the_path_of_each_recording(tmp_path):
    entries = [
        {"file": "01.wav", "speaker": "child-01", "age_group": "child", "kind": "n", "accepted": "5", "said": "five", "label": 1},
        {"file": "02.wav", "speaker": "child-01", "age_group": "child", "kind": "w", "accepted": "blue", "said": "red", "label": 0},
    ]
    write_manifest(tmp_path / "manifest.csv", entries)
    back = read_manifest(tmp_path / "manifest.csv")
    assert [r["said"] for r in back] == ["five", "red"] and [r["label"] for r in back] == [1, 0]
    assert back[0]["path"] == tmp_path / "01.wav"
    assert set(MANIFEST_FIELDS) == {"file", "speaker", "age_group", "kind", "accepted", "said", "label"}


def test_the_manifest_has_no_name_only_a_speaker_code():
    assert "name" not in MANIFEST_FIELDS and "speaker" in MANIFEST_FIELDS


# ---- word error rate -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reference", "heard", "wer"),
    [
        ("what is two plus three", "what is two plus three", 0.0),
        ("what is two plus three", "What is two plus three?", 0.0),  # case and punctuation do not count
        ("what is two plus three", "what is 2 plus 3", 0.0),  # digits and words are the same word
        ("twenty one", "21", 0.0),
        ("twenty-one", "twenty one", 0.0),
        ("the sky is blue", "the sky is red", 0.25),  # one substitution in four words
        ("the sky is blue", "the sky blue", 0.25),  # one deletion
        ("the sky is blue", "the sky is very blue", 0.25),  # one insertion
        ("blue", "", 1.0),
        ("blue", "thighs", 1.0),
        ("", "", 0.0),
    ],
)
def test_word_error_rate(reference, heard, wer):
    assert word_error_rate(reference, heard) == pytest.approx(wer)


def test_a_rambling_transcript_can_exceed_100_percent():
    assert word_error_rate("blue", "it is blue and then some more words") > 1


def test_normalisation():
    assert normalize_words("Five!") == ["five"] and normalize_words("") == []
    assert normalize_words("100") == ["one", "hundred"] and normalize_words("42") == ["forty", "two"]
    assert normalize_words("250") == ["two", "hundred", "fifty"] and normalize_words("2026") == ["two", "zero", "two", "six"]
    assert word_error_rate("a hundred", "100") == pytest.approx(0.5)  # "a" is not "one": an honest difference


# ---- evaluation per age group --------------------------------------------------------------------------


def entry(path, group, kind, accepted, said, label):
    return {"path": Path(path), "age_group": group, "kind": kind, "accepted": accepted, "said": said, "label": label}


def test_accuracy_and_word_error_are_reported_per_age_group():
    heard_by_file = {  # what a pretend speech recognition "heard"
        "a1.wav": "five", "a2.wav": "red", "c1.wav": "thighs", "c2.wav": "blue", "c3.wav": "red",
    }  # fmt: skip
    entries = [
        entry("a1.wav", "adult", "n", "5", "five", 1),  # heard right, judged right
        entry("a2.wav", "adult", "w", "blue", "red", 0),  # a wrong answer, judged wrong
        entry("c1.wav", "child", "n", "5", "five", 1),  # a right answer mis-heard: rejected
        entry("c2.wav", "child", "w", "blue", "blue", 1),
        entry("c3.wav", "child", "w", "blue", "blue", 1),  # heard "red": rejected
    ]
    report = evaluate(entries, lambda path, hotwords: heard_by_file[path.name], use_hotwords=False)
    assert report["adult"] == {"recordings": 2, "accuracy_pct": 100.0, "wrong_accepted": 0, "right_rejected": 0, "mean_wer_pct": 0.0}
    assert report["child"]["recordings"] == 3 and report["child"]["accuracy_pct"] == 33.3
    assert report["child"]["right_rejected"] == 2 and report["child"]["wrong_accepted"] == 0
    assert report["child"]["mean_wer_pct"] == pytest.approx(66.7, abs=0.1)


def test_hotwords_are_handed_to_the_recogniser_only_when_asked():
    seen = []
    entries = [entry("a.wav", "adult", "w", "circle|round", "round", 1)]
    evaluate(entries, lambda path, hotwords: seen.append(hotwords) or "round", use_hotwords=True)
    evaluate(entries, lambda path, hotwords: seen.append(hotwords) or "round", use_hotwords=False)
    assert seen == [("circle", "round"), ()]


def test_a_wrong_answer_that_gets_accepted_is_counted_as_such():
    report = evaluate([entry("a.wav", "child", "w", "cold", "colt", 0)], lambda path, hotwords: "cold", use_hotwords=True)
    assert report["child"]["wrong_accepted"] == 1 and report["child"]["accuracy_pct"] == 0.0


# ---- recording helpers ------------------------------------------------------------------------------


def test_the_recording_command_uses_the_projects_audio_format():
    command = ffmpeg_record_command("ffmpeg", "dshow", "Microphone (USB)", 3.5, Path("out/01.wav"))
    assert command[command.index("-i") + 1] == "audio=Microphone (USB)"  # Windows device naming
    assert command[command.index("-t") + 1] == "3.5"
    assert command[command.index("-ar") + 1] == "16000" and command[command.index("-ac") + 1] == "1"
    assert command[command.index("-sample_fmt") + 1] == "s16" and command[-1] == str(Path("out/01.wav"))


def test_on_other_systems_the_device_is_used_as_given():
    command = ffmpeg_record_command("ffmpeg", "alsa", "default", 4, Path("x.wav"))
    assert command[command.index("-f") + 1] == "alsa" and command[command.index("-i") + 1] == "default"


def test_the_level_of_a_recording_tells_speech_from_silence(tmp_path):
    from doll_server.core import audio

    loud = np.sin(np.linspace(0, 400, 16_000)) * 8000
    (tmp_path / "loud.wav").write_bytes(audio.pcm16_to_wav(loud.astype("<i2").tobytes()))
    (tmp_path / "quiet.wav").write_bytes(audio.pcm16_to_wav(bytes(32_000)))
    assert recording_level(tmp_path / "loud.wav") > 5000 and recording_level(tmp_path / "quiet.wav") == 0.0
    (tmp_path / "empty.wav").write_bytes(audio.pcm16_to_wav(b""))
    assert recording_level(tmp_path / "empty.wav") == 0.0
