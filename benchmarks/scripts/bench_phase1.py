"""Phase 1 benchmark: time every step of a full turn over HTTP.

Method (benchmarks/README.md): the same 20 questions, each repeated several times, one warm-up
turn first (models load on the first call). Reports median and 95th percentile per step and
saves every measurement to benchmarks/results/ so the final tables can be rebuilt.

Usage (server must be running):
    python benchmarks/scripts/bench_phase1.py --repeats 3 --label pc
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import statistics
import time
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
STEPS = ["stt_ms", "llm_first_token_ms", "llm_ms", "tts_ms", "total_ms"]


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(pct / 100 * (len(ordered) - 1)))]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--token", default="change-me")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--samples", type=Path, default=ROOT / "server" / "tests" / "samples")
    parser.add_argument("--label", default="pc", help="name of this run, e.g. the model profile")
    parser.add_argument(
        "--pause", type=float, default=0.0,
        help="seconds of rest between turns (not measured): a real child leaves gaps, "
        "so the GPU/CPU are not always warm",
    )
    args = parser.parse_args()

    files = sorted(args.samples.glob("q*.wav"))
    if not files:
        raise SystemExit(f"no q*.wav files in {args.samples} (run server/scripts/make_samples.py)")

    headers = {"Authorization": f"Bearer {args.token}"}
    info = httpx.get(f"{args.url}/health", timeout=10).json()

    def turn(path: Path) -> dict[str, float]:
        start = time.perf_counter()
        r = httpx.post(f"{args.url}/talk", content=path.read_bytes(), headers=headers, timeout=300)
        r.raise_for_status()
        return {**json.loads(r.headers["x-timings"]), "round_trip_ms": (time.perf_counter() - start) * 1000}

    print(f"warm-up turn ({info})")
    turn(files[0])

    rows = []
    for run in range(1, args.repeats + 1):
        for path in files:
            time.sleep(args.pause)
            rows.append({"run": run, "file": path.name, **turn(path)})
        print(f"run {run}/{args.repeats} done")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = ROOT / "benchmarks" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    base = out_dir / f"phase1_{args.label}_{stamp}"

    with base.with_suffix(".csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    summary = {
        "label": args.label,
        "server": info,
        "machine": {"cpu": platform.processor(), "os": platform.platform(), "python": platform.python_version()},
        "turns": len(rows),
        "median_ms": {k: round(statistics.median(r[k] for r in rows), 1) for k in [*STEPS, "round_trip_ms"]},
        "p95_ms": {k: round(percentile([r[k] for r in rows], 95), 1) for k in [*STEPS, "round_trip_ms"]},
    }
    base.with_suffix(".json").write_text(json.dumps(summary, indent=2))

    print(f"\n{len(rows)} turns, results in {base.name}.csv / .json")
    print(f"{'step':<20}{'median ms':>12}{'p95 ms':>12}")
    for k in [*STEPS, "round_trip_ms"]:
        print(f"{k:<20}{summary['median_ms'][k]:>12}{summary['p95_ms'][k]:>12}")


if __name__ == "__main__":
    main()
