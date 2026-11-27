"""Guided recording of real voices, to measure the doll with people instead of a synthetic voice.

For each prompt the script shows what to say, waits for Enter, records a few seconds from the microphone with ffmpeg, and
saves it with a manifest (server/tests/samples/real/<speaker>/manifest.csv). You can stop at any time and resume later.

  1. List the microphones:     python scripts/record_voices.py --list-devices
  2. Record a speaker:         python scripts/record_voices.py --speaker child-01 --age-group child --consent-given --device "Microphone (...)"
  3. Measure:                  python benchmarks/scripts/bench_real_voices.py

PRIVACY AND CONSENT (important): recordings of a child need the written permission of a parent, who may see and delete them at any
time. Speakers are only a code ("child-01"), never a name. Recordings stay on this computer and are never committed (.gitignore).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from doll_server.tools.voices import (
    AGE_GROUPS,
    build_prompts,
    ffmpeg_record_command,
    read_manifest,
    recording_level,
    write_manifest,
)

SERVER = Path(__file__).resolve().parents[1]
QUIET_BELOW = 150.0  # RMS: under this the microphone probably did not pick the voice up


def list_devices(ffmpeg: str) -> None:
    result = subprocess.run([ffmpeg, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                            capture_output=True, text=True, check=False)  # fmt: skip
    print("\n".join(line for line in result.stderr.splitlines() if "audio" in line.lower() or "dshow" in line.lower()))
    print('\nUse the name in quotes with --device, for example --device "Microphone (Realtek Audio)"')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list-devices", action="store_true")
    parser.add_argument("--speaker", help='a code such as "child-01" or "adult-02", never a name')
    parser.add_argument("--age-group", choices=AGE_GROUPS)
    parser.add_argument("--consent-given", action="store_true", help="the speaker (or the parent of a child) agreed")
    parser.add_argument("--device", help="the microphone name from --list-devices")
    parser.add_argument("--input-format", default="dshow", help="dshow (Windows), alsa (Linux), avfoundation (Mac)")
    parser.add_argument("--count", type=int, default=60, help="how many prompts")
    parser.add_argument("--seconds", type=float, default=3.5)
    parser.add_argument("--seed", type=int, default=1, help="the same seed gives every speaker the same prompts")
    parser.add_argument("--out", type=Path, default=SERVER / "tests" / "samples" / "real")
    args = parser.parse_args()

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        sys.exit("ffmpeg is not installed or not on the PATH")
    if args.list_devices:
        return list_devices(ffmpeg)
    if not (args.speaker and args.age_group and args.device):
        sys.exit("give --speaker, --age-group and --device (see --list-devices)")
    if not args.consent_given:
        sys.exit("Recordings need the speaker's agreement (a child's parent must agree in writing). Add --consent-given once you have it.")

    rows = json.loads((SERVER / "tests" / "data" / "labelled_answers.json").read_text(encoding="utf-8"))["rows"]
    prompts = build_prompts(rows, args.count, args.seed)
    folder = args.out / args.speaker
    folder.mkdir(parents=True, exist_ok=True)
    manifest_path = folder / "manifest.csv"
    entries = [{k: v for k, v in e.items() if k != "path"} for e in read_manifest(manifest_path)] if manifest_path.exists() else []
    done = {e["file"] for e in entries}

    print(f"\n{args.speaker} ({args.age_group}), {len(prompts)} prompts, {len(done)} already recorded.")
    print("Sit close to the microphone in a quiet room. For each line: press Enter, then say it naturally.")
    print("After each one: Enter = keep, r = record again, s = skip, q = stop (you can resume later).\n")

    for p in prompts:
        name = f"{p.index:02d}.wav"
        if name in done:
            continue
        while True:
            input(f'[{p.index}/{len(prompts)}]  Say:  "{p.said}"   (Enter to start) ')
            path = folder / name
            command = ffmpeg_record_command(ffmpeg, args.input_format, args.device, args.seconds, path)
            print("   ...recording", end="", flush=True)
            result = subprocess.run(command, capture_output=True, text=True, check=False)
            if result.returncode != 0 or not path.exists():
                sys.exit(f"\nrecording failed: {result.stderr.strip()}")
            level = recording_level(path)
            print(f" done (loudness {level:.0f}){'  <- very quiet: is the microphone right?' if level < QUIET_BELOW else ''}")
            answer = input("   Enter = keep, r = again, s = skip, q = stop: ").strip().lower()
            if answer == "r":
                continue
            if answer == "q":
                write_manifest(manifest_path, entries)
                return print(f"stopped; {len(entries)} recordings saved in {folder}")
            if answer != "s":
                entries.append({"file": name, "speaker": args.speaker, "age_group": args.age_group, "kind": p.kind,
                                "accepted": p.accepted, "said": p.said, "label": p.label})  # fmt: skip
                write_manifest(manifest_path, entries)  # saved after every recording: nothing is lost
            else:
                path.unlink(missing_ok=True)
            break
    print(f"\nFinished: {len(entries)} recordings in {folder}. Now run: python benchmarks/scripts/bench_real_voices.py")


if __name__ == "__main__":
    main()
