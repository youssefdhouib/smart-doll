"""Measure the doll's speech understanding on REAL recordings (made with server/scripts/record_voices.py).

For both Whisper models, with and without hotwords, and separately for children and adults:
  accuracy        how often the tutor judged the answer as the person meant it (right as right, wrong as wrong)
  wrong accepted  a wrong answer counted right        right rejected  a right answer counted wrong
  mean WER        the share of words Whisper got wrong (digits and number words count as the same word)

Usage:  python benchmarks/scripts/bench_real_voices.py [--samples server/tests/samples/real]
Results are saved in benchmarks/results/. The recordings themselves are never saved there.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--samples", type=Path, default=ROOT / "server" / "tests" / "samples" / "real")
    args = parser.parse_args()

    from doll_server.config import Settings
    from doll_server.core.audio import SAMPLE_RATE, resample_pcm16, wav_to_pcm16
    from doll_server.engines.whisper_stt import WhisperSTT
    from doll_server.tools.voices import evaluate, read_manifest

    manifests = sorted(args.samples.glob("*/manifest.csv"))
    if not manifests:
        raise SystemExit(f"no recordings found in {args.samples}: record some with server/scripts/record_voices.py")
    entries = [e for m in manifests for e in read_manifest(m)]
    speakers = sorted({e["speaker"] for e in entries})
    print(f"{len(entries)} recordings from {len(speakers)} speakers: {', '.join(speakers)}")

    settings = Settings(_env_file=None)
    result: dict = {"recordings": len(entries), "speakers": len(speakers), "results": {}}
    for model in ("tiny.en", "base.en"):
        stt = WhisperSTT(model, settings.models_dir / "whisper")

        def transcribe(path: Path, hotwords: tuple[str, ...], stt=stt) -> str:
            pcm, rate = wav_to_pcm16(path.read_bytes())
            return stt.transcribe(resample_pcm16(pcm, rate, SAMPLE_RATE), SAMPLE_RATE, hotwords)

        for use_hotwords in (False, True):
            name = f"{model}{' + hotwords' if use_hotwords else ''}"
            report = evaluate(entries, transcribe, use_hotwords)
            result["results"][name] = report
            for group, r in report.items():
                print(f"{name:<22} {group:<6} n={r['recordings']:<4} accuracy {r['accuracy_pct']:>5}%  "
                      f"wrong accepted {r['wrong_accepted']:<3} right rejected {r['right_rejected']:<3} WER {r['mean_wer_pct']:>5}%")  # fmt: skip

    out = ROOT / "benchmarks" / "results" / f"real_voices_{datetime.now():%Y%m%d-%H%M%S}.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"\nsaved {out.name}")


if __name__ == "__main__":
    main()
