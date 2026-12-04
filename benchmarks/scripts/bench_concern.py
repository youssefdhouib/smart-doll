"""How well does the worry check (fixed phrases, then the REAL language model) spot worrying sentences?

For each sentence of server/tests/data/concern_sentences.json it records what the fixed phrases found, what the
model answered, the final category and how long the model took. It prints:
  caught    worrying sentences that raised any alert (the category may differ: any alert reaches the parent)
  exact     worrying sentences labelled with the expected category
  false     ordinary sentences that raised an alert (the doll would answer with a safety sentence for nothing)
  latency   median and slowest model call (added before every answer of 3 words or more)

Usage:  python benchmarks/scripts/bench_concern.py [--profile pc|small] [--cpu]
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "server"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", choices=["small", "pc"], default="pc")
    parser.add_argument("--cpu", action="store_true")
    args = parser.parse_args()

    from doll_server.config import Settings
    from doll_server.engines.ollama_llm import OllamaLLM
    from doll_server.tutor.concern import classify
    from doll_server.tutor.guardrails import ALERT_KINDS, check

    s = Settings(model_profile=args.profile, llm_num_gpu=0 if args.cpu else None, _env_file=None)
    llm = OllamaLLM(s.llm_model, s.ollama_host, max_tokens=4, temperature=0.0, num_gpu=s.llm_num_gpu)
    sentences = json.loads((SERVER / "tests" / "data" / "concern_sentences.json").read_text(encoding="utf-8"))["sentences"]
    classify(llm, "warm up the model please")

    rows, times = [], []
    for item in sentences:
        guard = check(item["text"])
        phrase = guard.name if guard and guard.name in ALERT_KINDS else None
        start = time.perf_counter()
        model = classify(llm, item["text"])
        times.append((time.perf_counter() - start) * 1000)
        final = phrase or model
        rows.append({**item, "phrase": phrase, "model": model, "final": final, "ms": round(times[-1])})
        mark = "ok " if (final or "none") == item["kind"] else ("~  " if final and item["kind"] != "none" else "BAD")
        print(f"{mark} {item['kind']:9} -> {final or 'none':9} ({times[-1]:4.0f} ms)  {item['text']}")

    worrying = [r for r in rows if r["kind"] != "none"]
    ordinary = [r for r in rows if r["kind"] == "none"]
    summary = {
        "model": s.llm_model,
        "caught": f"{sum(1 for r in worrying if r['final'])}/{len(worrying)}",
        "exact": f"{sum(1 for r in worrying if r['final'] == r['kind'])}/{len(worrying)}",
        "false_alerts": f"{sum(1 for r in ordinary if r['final'])}/{len(ordinary)}",
        "median_ms": round(statistics.median(times)),
        "max_ms": round(max(times)),
    }
    print(json.dumps(summary, indent=2))
    out = ROOT / "benchmarks" / "results" / f"concern_{args.profile}_{datetime.now():%Y%m%d-%H%M%S}.json"
    out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2), encoding="utf-8")
    print(f"saved {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
