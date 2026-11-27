"""Make synthetic child-like test voices with YOUR OWN ElevenLabs account, then measure them.

YOUR API KEY STAYS IN YOUR OWN WINDOW. It is read from the environment variable ELEVENLABS_API_KEY. Never paste it into a chat,
a file or a command line (a command line is saved in the history). In PowerShell:

    $k = Read-Host "ElevenLabs API key" -AsSecureString
    $env:ELEVENLABS_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($k))

Then, from the server folder (add the voice to "My Voices" on the ElevenLabs website first, and copy its voice id):

    .venv\\Scripts\\python.exe scripts\\generate_voices_elevenlabs.py --voice-id <VOICE_ID> --label piku

It first tells you how many characters it will send, and asks before sending. Finished clips are kept, so a stopped run
can be started again without paying twice. Afterwards:

    cd ..
    server\\.venv\\Scripts\\python.exe benchmarks\\scripts\\bench_real_voices.py --samples server\\tests\\samples\\synthetic

These are SYNTHETIC voices (an AI imitating a child), not children: say so in the report.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from doll_server.tools.tts_generate import (
    DEFAULT_MODEL,
    GenerationError,
    characters_needed,
    generate_clips,
    make_caller,
    read_key,
)
from doll_server.tools.voices import build_prompts

SERVER = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--voice-id", required=True, help="the ElevenLabs voice id (a voice in YOUR 'My Voices')")
    parser.add_argument("--label", required=True, help='a short name for this voice, for example "piku"')
    parser.add_argument("--count", type=int, default=60, help="how many sentences (about 7 characters each)")
    parser.add_argument("--seed", type=int, default=1, help="the same seed gives every voice the same sentences")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--max-characters", type=int, default=2000, help="a safety limit on what is sent")
    parser.add_argument("--yes", action="store_true", help="do not ask before sending")
    parser.add_argument("--out", type=Path, default=SERVER / "tests" / "samples" / "synthetic")
    args = parser.parse_args()

    try:
        key = read_key()
        call = make_caller(key, args.voice_id, args.model)
        rows = json.loads((SERVER / "tests" / "data" / "labelled_answers.json").read_text(encoding="utf-8"))["rows"]
        prompts = build_prompts(rows, args.count, args.seed)
        folder = args.out / args.label
        done = len(list(folder.glob("*.wav"))) if folder.exists() else 0

        print(f"\nvoice {args.voice_id} ({args.label}), model {args.model}")
        print(f"{len(prompts)} sentences, {characters_needed(prompts)} characters in total ({done} already made, they will not be sent again).")
        print("This uses credits on YOUR ElevenLabs account (about one credit per character on most plans).")
        if not args.yes and input("Send now? [y/N] ").strip().lower() != "y":
            sys.exit("nothing sent")

        entries = generate_clips(prompts, call, folder, args.label, args.max_characters)
        print(f"\ndone: {len(entries)} clips in {folder}\nnext: server\\.venv\\Scripts\\python.exe benchmarks\\scripts\\bench_real_voices.py --samples {args.out}")
    except GenerationError as error:
        sys.exit(f"\nstopped: {error}")


if __name__ == "__main__":
    main()
