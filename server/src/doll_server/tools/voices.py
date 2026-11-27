"""Tools to measure the doll with REAL voices (adults, and children with a parent's consent).

- build_prompts: what to ask a speaker to say (a balanced mix of right and wrong answers)
- the manifest: a small CSV that says, for every recording, what was asked and who spoke (age group only)
- word_error_rate: how many words the speech recognition got wrong (numbers compared fairly)
- evaluate: the answer-checking accuracy and word error rate per age group

Privacy: recordings and manifests stay on the computer (never committed, see .gitignore). Speakers are identified by
a code like "child-01", never by name.
"""

from __future__ import annotations

import csv
import random
import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..tutor.checker import check_answer

KINDS = {"n": "number", "w": "word"}
MANIFEST_FIELDS = ["file", "speaker", "age_group", "kind", "accepted", "said", "label"]
AGE_GROUPS = ("child", "adult")

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
         "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]  # fmt: skip
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


@dataclass(frozen=True)
class Prompt:
    index: int
    kind: str  # "n" or "w"
    accepted: str  # accepted answers separated by |
    said: str  # what the speaker is asked to say
    label: int  # 1 = a right answer, 0 = a wrong one


def build_prompts(rows: Sequence[Sequence[Any]], count: int = 60, seed: int = 1) -> list[Prompt]:
    """Pick `count` utterances from the labelled answers: half right, half wrong, shuffled, no empty ones."""
    rng = random.Random(seed)
    usable = [r for r in rows if str(r[2]).strip()]
    right = [r for r in usable if r[3] == 1]
    wrong = [r for r in usable if r[3] == 0]
    rng.shuffle(right)
    rng.shuffle(wrong)
    half = count // 2
    chosen = right[:half] + wrong[: count - half]
    rng.shuffle(chosen)
    return [Prompt(i, str(k), str(a), str(s), int(label)) for i, (k, a, s, label) in enumerate(chosen, start=1)]


def write_manifest(path: Path, entries: Sequence[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS)
        writer.writeheader()
        writer.writerows(entries)


def read_manifest(path: Path) -> list[dict[str, Any]]:
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        row["label"] = int(row["label"])
        row["path"] = path.parent / row["file"]
    return rows


# ---- word error rate ---------------------------------------------------------------------------


def _number_words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (f" {_ONES[n % 10]}" if n % 10 else "")
    if n < 1000:
        rest = n % 100
        return f"{_ONES[n // 100]} hundred" + (f" {_number_words(rest)}" if rest else "")
    return " ".join(_ONES[int(digit)] for digit in str(n))  # a very big number: read digit by digit


def normalize_words(text: str) -> list[str]:
    """Lower case, no punctuation, digits written as words ("5" and "five" are the same word)."""
    text = re.sub(r"(\d+)", lambda m: f" {_number_words(int(m.group(1)))} ", text.lower().replace("-", " "))
    return re.findall(r"[a-z']+", text)


def word_error_rate(reference: str, heard: str) -> float:
    """(substitutions + deletions + insertions) / words in the reference. 0 = perfect. Can be above 1."""
    ref, hyp = normalize_words(reference), normalize_words(heard)
    if not ref:
        return 0.0 if not hyp else float(len(hyp))
    previous = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, start=1):
        current = [i]
        for j, h in enumerate(hyp, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (r != h)))
        previous = current
    return previous[-1] / len(ref)


# ---- evaluation -------------------------------------------------------------------------------------


def evaluate(
    entries: Sequence[dict[str, Any]],
    transcribe: Callable[[Path, tuple[str, ...]], str],
    use_hotwords: bool,
) -> dict[str, dict[str, Any]]:
    """Per age group: answers judged right or wrong against the label, and the mean word error rate.

    transcribe(path, hotwords) returns what the speech recognition heard.
    """
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in entries:
        answers = tuple(entry["accepted"].split("|"))
        heard = transcribe(entry["path"], answers if use_hotwords else ())
        judged = check_answer(heard, KINDS[entry["kind"]], answers).correct
        groups[entry["age_group"]].append(
            {"judged": judged, "label": bool(entry["label"]), "wer": word_error_rate(entry["said"], heard)}
        )

    report: dict[str, dict[str, Any]] = {}
    for group, items in sorted(groups.items()):
        wrong = sum(i["judged"] != i["label"] for i in items)
        report[group] = {
            "recordings": len(items),
            "accuracy_pct": round(100 * (1 - wrong / len(items)), 1),
            "wrong_accepted": sum(i["judged"] and not i["label"] for i in items),
            "right_rejected": sum(i["label"] and not i["judged"] for i in items),
            "mean_wer_pct": round(100 * sum(i["wer"] for i in items) / len(items), 1),
        }
    return report


# ---- recording helpers (the script itself needs a microphone, these parts do not) ------------------------


def ffmpeg_record_command(
    ffmpeg: str, input_format: str, device: str, seconds: float, out_path: Path
) -> list[str]:
    """The ffmpeg command that records `seconds` of the microphone as 16 kHz, 16-bit, mono WAV (the project's format)."""
    source = f"audio={device}" if input_format == "dshow" else device  # Windows names devices "audio=NAME"
    return [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-f", input_format, "-i", source,
        "-t", f"{seconds:g}", "-ar", "16000", "-ac", "1", "-sample_fmt", "s16", "-y", str(out_path),
    ]  # fmt: skip


def recording_level(path: Path) -> float:
    """Loudness of a recording (RMS of the 16-bit samples): about 300 or more is clearly speech, under 100 is nearly silent."""
    import wave

    import numpy as np

    with wave.open(str(path), "rb") as w:
        samples = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64)
    return float(np.sqrt(np.mean(samples**2))) if len(samples) else 0.0
