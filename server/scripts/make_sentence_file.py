"""Write the sentences to paste into the ElevenLabs WEBSITE (Text to Speech), one long text with a pause after each sentence.

    server\\.venv\\Scripts\\python.exe server\\scripts\\make_sentence_file.py

It writes two files in server\\tests\\samples\\synthetic\\ (kept out of git):
  sentences.txt           what you PASTE into ElevenLabs: every sentence followed by a 3 second pause tag
  sentences_numbered.txt  the same sentences numbered, to read along or check by ear

Use the same --count and --seed later when you cut the export (the defaults match), so clip 17 is sentence 17.
No key, no internet, nothing is sent anywhere by this script.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from doll_server.tools.voices import build_prompts

SERVER = Path(__file__).resolve().parents[1]
PAUSE = '<break time="3.0s" />'  # 3 seconds is the longest pause ElevenLabs allows in one tag


def sentence_text(said: str) -> str:
    return said.strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--count", type=int, default=60)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", type=Path, default=SERVER / "tests" / "samples" / "synthetic")
    args = parser.parse_args()

    rows = json.loads((SERVER / "tests" / "data" / "labelled_answers.json").read_text(encoding="utf-8"))["rows"]
    prompts = build_prompts(rows, args.count, args.seed)
    args.out.mkdir(parents=True, exist_ok=True)

    paste = "\n".join(f"{sentence_text(p.said)}. {PAUSE}" for p in prompts) + "\n"
    (args.out / "sentences.txt").write_text(paste, encoding="utf-8")
    (args.out / "sentences_plain.txt").write_text("".join(f"{sentence_text(p.said)}.\n" for p in prompts), encoding="utf-8")  # no tags: the website editor reads them aloud
    (args.out / "sentences_numbered.txt").write_text("".join(f"{p.index:02d}  {sentence_text(p.said)}\n" for p in prompts), encoding="utf-8")

    visible = sum(len(sentence_text(p.said)) + 2 for p in prompts)
    print(f"{len(prompts)} sentences written to {args.out}")
    print(f"about {visible} characters of speech (the pause tags do not count as speech, but may count toward the website's text limit)")
    print(f"paste the content of {args.out / 'sentences_plain.txt'} into ElevenLabs (the website editor does NOT understand pause tags)")


if __name__ == "__main__":
    main()
