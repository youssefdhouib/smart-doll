"""Stress test: how much does the doll's speech understanding suffer when the voice or the room gets harder?

The same spoken answers (made with Piper) are changed in 8 ways (higher child-like voice, noise, quiet microphone, echo, a combination)
and judged by the tutor, for the two Whisper models. HONEST LIMIT: a pitch-shifted adult is not a child, so this is a
"child-like stress test" and its numbers are optimistic for real children (see doll_server/tools/augment.py).

Usage:  python benchmarks/scripts/bench_stress.py [--count 80]
"""

from __future__ import annotations

import argparse
import json
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=80, help="how many spoken answers (half right, half wrong)")
    args = parser.parse_args()

    from doll_server.config import Settings
    from doll_server.core.audio import (
        SAMPLE_RATE,
        pcm16_to_wav,
        resample_pcm16,
        wav_to_pcm16,
    )
    from doll_server.engines.piper_tts import PiperTTS
    from doll_server.engines.whisper_stt import WhisperSTT
    from doll_server.tools.augment import CONDITIONS
    from doll_server.tools.voices import build_prompts, evaluate

    settings = Settings(_env_file=None)
    rows = json.loads((ROOT / "server" / "tests" / "data" / "labelled_answers.json").read_text(encoding="utf-8"))["rows"]
    prompts = build_prompts(rows, args.count, seed=1)
    tts = PiperTTS(settings.models_dir / "piper" / "en_US-lessac-medium.onnx")

    work = Path(tempfile.mkdtemp(prefix="stress_"))
    entries = []
    for p in prompts:
        clean = resample_pcm16(tts.synthesize(p.said), tts.sample_rate, SAMPLE_RATE)
        for number, (name, make) in enumerate(CONDITIONS.items()):
            path = work / f"{p.index:03d}_{number}.wav"
            path.write_bytes(pcm16_to_wav(make(clean)))
            # the evaluation groups by "age_group": here the group is the condition
            entries.append({"path": path, "age_group": name, "kind": p.kind, "accepted": p.accepted, "said": p.said, "label": p.label})
    print(f"{len(prompts)} answers x {len(CONDITIONS)} conditions = {len(entries)} recordings")

    result: dict = {"answers": len(prompts), "conditions": list(CONDITIONS), "results": {}}
    for model, use_hotwords in (("tiny.en", True), ("base.en", False), ("base.en", True)):
        stt = WhisperSTT(model, settings.models_dir / "whisper")

        def transcribe(path: Path, hotwords: tuple[str, ...], stt=stt) -> str:
            pcm, rate = wav_to_pcm16(path.read_bytes())
            return stt.transcribe(resample_pcm16(pcm, rate, SAMPLE_RATE), SAMPLE_RATE, hotwords)

        label = f"{model}{' + hotwords' if use_hotwords else ''}"
        report = evaluate(entries, transcribe, use_hotwords)
        result["results"][label] = {name: report[name] for name in CONDITIONS}
        print(f"\n{label}\n{'condition':<40}{'accuracy':>9}{'wrong acc.':>11}{'right rej.':>11}{'WER':>7}")
        for name in CONDITIONS:
            r = report[name]
            print(f"{name:<40}{r['accuracy_pct']:>8}%{r['wrong_accepted']:>11}{r['right_rejected']:>11}{r['mean_wer_pct']:>6}%")

    out = ROOT / "benchmarks" / "results" / f"stress_{datetime.now():%Y%m%d-%H%M%S}.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"\nsaved {out.name}")
    for f in work.iterdir():
        f.unlink()
    work.rmdir()


if __name__ == "__main__":
    main()
