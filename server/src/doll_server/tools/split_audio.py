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


# ---- cutting by word timing (when the voice leaves only short pauses) ---------------------------------------


def align_sentences(
    words: list[tuple[str, float, float]], sentences: list[str], total_s: float, pad_s: float = 0.12
) -> tuple[list[tuple[float, float]] | None, list[int]]:
    """Time range (seconds) of each sentence, found by lining up the heard words (word, start, end) with the expected sentences in order.

    Returns (ranges, missing). `missing` lists the sentences (1-based) with no heard word at all: if any, ranges is None, because a clip
    cut for a sentence nobody heard would be a guess. Cuts fall in the middle of the gap between two sentences.
    """
    from difflib import SequenceMatcher

    from .voices import normalize_words

    expected: list[str] = []
    owner: list[int] = []
    for i, sentence in enumerate(sentences):
        for w in normalize_words(sentence):
            expected.append(w)
            owner.append(i)
    heard: list[str] = []
    times: list[tuple[float, float]] = []
    for text, start, end in words:
        for w in normalize_words(text):
            heard.append(w)
            times.append((start, end))

    spans: dict[int, list[float]] = {}
    used = [False] * len(heard)
    for block in SequenceMatcher(None, expected, heard, autojunk=False).get_matching_blocks():
        for k in range(block.size):
            used[block.b + k] = True
            start, end = times[block.b + k]
            span = spans.setdefault(owner[block.a + k], [start, end])
            span[0], span[1] = min(span[0], start), max(span[1], end)

    # A word that sounds like another ("ate" heard as "eight", "won" as "one") does not match, but it still sits between the
    # neighbouring sentences: give the words left over in a gap to the unmatched sentences there, in order.
    i = 0
    while i < len(sentences):
        if i in spans:
            i += 1
            continue
        j = i
        while j < len(sentences) and j not in spans:
            j += 1
        low = spans[i - 1][1] - 0.05 if i else -1.0
        high = spans[j][0] + 0.05 if j < len(sentences) else float("inf")
        left = [times[k] for k in range(len(heard)) if not used[k] and times[k][0] >= low and times[k][1] <= high]
        if len(left) >= j - i:
            for n in range(i, j):
                chunk = left[(n - i) * len(left) // (j - i) : (n - i + 1) * len(left) // (j - i)]
                spans[n] = [chunk[0][0], chunk[-1][1]]
        i = j

    missing = [i + 1 for i in range(len(sentences)) if i not in spans]
    if missing:
        return None, missing
    ranges: list[tuple[float, float]] = []
    for i in range(len(sentences)):
        start, end = spans[i]
        before = (spans[i - 1][1] + start) / 2 if i else 0.0
        after = (end + spans[i + 1][0]) / 2 if i + 1 < len(sentences) else total_s
        ranges.append((max(before, start - pad_s), min(after, end + pad_s) if i + 1 < len(sentences) else min(total_s, end + pad_s)))
    if any(b <= a for a, b in ranges):  # the heard order disagreed with the expected order: refuse rather than cut nonsense
        return None, [i + 1 for i, (a, b) in enumerate(ranges) if b <= a]
    return ranges, []


def transcribe_words(pcm: bytes, model: str, download_root: Path, rate: int = SAMPLE_RATE) -> list[tuple[str, float, float]]:
    """Every word heard in the audio with its start and end time in seconds (faster-whisper, on the CPU)."""
    from faster_whisper import WhisperModel

    from ..core.audio import pcm16_to_float32

    whisper = WhisperModel(model, device="cpu", compute_type="int8", download_root=str(download_root))
    segments, _ = whisper.transcribe(pcm16_to_float32(pcm), language="en", word_timestamps=True, condition_on_previous_text=False, vad_filter=False)
    return [(w.word, float(w.start), float(w.end)) for s in segments for w in (s.words or [])]
