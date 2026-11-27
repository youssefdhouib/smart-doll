"""Cut ONE long audio file (all the test sentences read one after the other, with long pauses) into one clip per sentence.

Used when the voices are generated on a website that gives a single export. It finds the silences between the sentences.
It insists on getting EXACTLY the number of clips that was expected: a wrong count means a clip would be matched to the wrong
sentence, so it refuses instead of guessing.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np

from ..core.audio import SAMPLE_RATE, SAMPLE_WIDTH

FRAME_MS = 20
MIN_CLIP_S = 0.12  # anything shorter is a click, not speech
PAD_S = 0.15  # a little air kept around each clip
# From the safest (long pauses only) to the most sensitive. The first one that gives the expected number wins.
SILENCES_S = (2.0, 1.6, 1.3, 1.0, 0.8, 0.6)


class SplitError(RuntimeError):
    """The audio could not be read or cut into the expected number of clips."""


def decode_audio(path: Path, rate: int = SAMPLE_RATE) -> bytes:
    """Any audio file (mp3, wav, m4a...) to 16-bit mono PCM at the project's rate, with ffmpeg."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise SplitError("ffmpeg is needed to read the audio file")
    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(path), "-f", "s16le", "-ar", str(rate), "-ac", "1", "-"],
        capture_output=True, check=False, timeout=300,
    )  # fmt: skip
    if result.returncode != 0 or not result.stdout:
        raise SplitError(f"ffmpeg could not read {path.name}: {result.stderr.decode(errors='replace').strip()[:200]}")
    return result.stdout


def find_clips(pcm: bytes, min_silence_s: float, rate: int = SAMPLE_RATE) -> list[tuple[int, int]]:
    """(start, end) sample positions of each stretch of speech, where pauses of at least `min_silence_s` separate the clips."""
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float64)
    frame = rate * FRAME_MS // 1000
    count = len(samples) // frame
    if count == 0:
        return []
    rms = np.sqrt((samples[: count * frame].reshape(count, frame) ** 2).mean(axis=1))
    threshold = max(40.0, 0.04 * float(np.percentile(rms, 95)))  # relative to the loudest speech: a quiet "um" is still found
    loud = rms > threshold

    runs: list[list[int]] = []
    start = None
    for i, is_loud in enumerate(loud):
        if is_loud and start is None:
            start = i
        elif not is_loud and start is not None:
            runs.append([start, i])
            start = None
    if start is not None:
        runs.append([start, count])

    gap_frames = int(min_silence_s * 1000 / FRAME_MS)
    merged: list[list[int]] = []
    for run in runs:
        if merged and run[0] - merged[-1][1] < gap_frames:
            merged[-1][1] = run[1]  # a short pause inside a sentence: same clip
        else:
            merged.append(run)
    merged = [r for r in merged if (r[1] - r[0]) * FRAME_MS / 1000 >= MIN_CLIP_S]

    pad = int(PAD_S * rate)
    clips = []
    for index, (a, b) in enumerate(merged):
        begin, end = a * frame, b * frame
        previous_end = merged[index - 1][1] * frame if index else 0
        next_begin = merged[index + 1][0] * frame if index + 1 < len(merged) else len(samples)
        clips.append((max(begin - pad, (previous_end + begin) // 2 if index else 0), min(end + pad, (end + next_begin) // 2 if index + 1 < len(merged) else len(samples))))
    return clips


def split_into(pcm: bytes, expected: int, rate: int = SAMPLE_RATE) -> tuple[list[bytes] | None, dict[float, int]]:
    """The clips as PCM, or None when no setting gives exactly `expected` clips. Also the number of clips found for each setting."""
    found: dict[float, int] = {}
    for silence in SILENCES_S:
        ranges = find_clips(pcm, silence, rate)
        found[silence] = len(ranges)
        if len(ranges) == expected:
            return [pcm[a * SAMPLE_WIDTH : b * SAMPLE_WIDTH] for a, b in ranges], found
    return None, found


def alignment_score(expected: list[str], heard: list[str]) -> float:
    """Share of clips whose transcript matches THEIR OWN sentence at least as well as any other sentence.

    High (above about 0.5): the clips line up with the sentences. Low: the cut is probably shifted or mixed up. A clip that
    was heard as nothing, or matches nothing at all, does not count as a match.
    """
    from rapidfuzz import fuzz

    from .voices import normalize_words

    exp = [" ".join(normalize_words(e)) for e in expected]
    own = 0
    for index, text in enumerate(heard):
        words = " ".join(normalize_words(text))
        scores = [fuzz.ratio(words, e) for e in exp]
        if scores and scores[index] > 0 and scores[index] >= max(scores):
            own += 1
    return own / len(heard) if heard else 0.0
