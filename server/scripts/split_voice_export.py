"""Cut the ONE audio file you downloaded from the ElevenLabs website into one clip per sentence, ready for the benchmark.

    server\\.venv\\Scripts\\python.exe server\\scripts\\split_voice_export.py --audio <your export.mp3> --label piku

It finds the pauses between the sentences. It needs EXACTLY the expected number of clips (60 by default): a different count would
put a clip under the wrong sentence, so it refuses and tells you what it found. Then it listens to every clip with the small Whisper
model and checks the clips mostly match their own sentence (a shifted cut would be caught here). Nothing is sent anywhere.

Then measure:
    server\\.venv\\Scripts\\python.exe benchmarks\\scripts\\bench_real_voices.py --samples server\\tests\\samples\\synthetic
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from doll_server.core.audio import SAMPLE_RATE, pcm16_to_wav
from doll_server.tools.split_audio import SplitError, alignment_score, decode_audio, split_into
from doll_server.tools.voices import build_prompts, write_manifest

SERVER = Path(__file__).resolve().parents[1]
MIN_ALIGNMENT = 0.5


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--audio", type=Path, required=True, help="the file downloaded from ElevenLabs (mp3 or wav)")
    parser.add_argument("--label", required=True, help='a short name for this voice, for example "piku"')
    parser.add_argument("--count", type=int, default=60)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", type=Path, default=SERVER / "tests" / "samples" / "synthetic")
    parser.add_argument("--no-check", action="store_true", help="skip listening to the clips afterwards")
    args = parser.parse_args()

    rows = json.loads((SERVER / "tests" / "data" / "labelled_answers.json").read_text(encoding="utf-8"))["rows"]
    prompts = build_prompts(rows, args.count, args.seed)
    try:
        pcm = decode_audio(args.audio)
    except SplitError as error:
        sys.exit(f"stopped: {error}")
    print(f"{len(pcm) / 2 / SAMPLE_RATE:.0f} seconds of audio read")

    clips, found = split_into(pcm, len(prompts))
    if clips is None:
        print(f"\nno clean cut by pauses (clips found at each pause length, seconds: clips): {', '.join(f'{s}: {n}' for s, n in found.items())}")
        print("trying by word timing: listening to the whole file with Whisper (a minute or two)...")
        from doll_server.config import Settings
        from doll_server.tools.split_audio import align_sentences, transcribe_words

        words = transcribe_words(pcm, "base.en", Settings(_env_file=None).models_dir / "whisper")
        total = len(pcm) / 2 / SAMPLE_RATE
        ranges, missing = align_sentences(words, [p.said for p in prompts], total)
        if ranges is None:
            sys.exit(f"stopped: {len(words)} words heard, but no word matched sentences {missing}. Nothing was written. Tell me this.")
        clips = [pcm[int(a * SAMPLE_RATE) * 2 : int(b * SAMPLE_RATE) * 2] for a, b in ranges]

    if not args.no_check:
        from doll_server.config import Settings
        from doll_server.engines.whisper_stt import WhisperSTT

        stt = WhisperSTT("tiny.en", Settings(_env_file=None).models_dir / "whisper")
        heard = [stt.transcribe(c, SAMPLE_RATE) for c in clips]
        score = alignment_score([p.said for p in prompts], heard)
        print(f"alignment check: {score:.0%} of the clips sound like their own sentence (needs at least {MIN_ALIGNMENT:.0%})")
        if score < MIN_ALIGNMENT:
            sys.exit("stopped: the clips do not seem to line up with the sentences. Nothing was written. Listen to the start of the export.")

    folder = args.out / args.label
    folder.mkdir(parents=True, exist_ok=True)
    entries = []
    for p, clip in zip(prompts, clips, strict=True):
        name = f"{p.index:02d}.wav"
        (folder / name).write_bytes(pcm16_to_wav(clip, SAMPLE_RATE))
        entries.append({"file": name, "speaker": args.label, "age_group": args.label, "kind": p.kind, "accepted": p.accepted, "said": p.said, "label": p.label})
    write_manifest(folder / "manifest.csv", entries)
    print(f"done: {len(entries)} clips in {folder}")
    print(f"next: server\\.venv\\Scripts\\python.exe benchmarks\\scripts\\bench_real_voices.py --samples {args.out}")


if __name__ == "__main__":
    main()
