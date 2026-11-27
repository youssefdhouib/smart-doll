"""Phase 2 benchmark: streamed turns over the WebSocket, audio sent in REAL TIME like the doll.

For every turn it measures what the child would notice:
  ttfa_client_ms  from the last sample of the question to the first sound of the reply
                  (includes the server's end-of-speech wait, STT, first sentence of the model, TTS)
  ttfa_server_ms  the part measured inside the server (STT + first sentence + TTS), from its log
  reply_end_ms    from the last sample of the question to the end of the reply

Usage (server must be running, and writing server/logs/turns.jsonl):
    python benchmarks/scripts/bench_phase2.py --repeats 5 --label pc
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import queue
import statistics
import threading
import time
from pathlib import Path

import httpx
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[2]
CHUNK_S = 0.020
RATE = 16_000
CHUNK_BYTES = int(RATE * CHUNK_S) * 2
COLUMNS = ["ttfa_client_ms", "ttfa_server_ms", "reply_end_ms"]


def read_wav_pcm(path: Path) -> bytes:
    import wave

    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == RATE and w.getnchannels() == 1 and w.getsampwidth() == 2
        return w.readframes(w.getnframes())


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(pct / 100 * (len(ordered) - 1)))]


def ws_log_lines(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if r.get("mode") == "ws"]


def run_turn(ws, question: bytes) -> dict[str, float]:
    signal = bytes(int(RATE * 0.3) * 2) + question + bytes(int(RATE * 1.2) * 2)
    speech_end_index = (int(RATE * 0.3) * 2 + len(question)) // CHUNK_BYTES
    events: queue.Queue = queue.Queue()

    def receive() -> None:
        while True:
            message = ws.recv()
            events.put((time.perf_counter(), message))
            if isinstance(message, str) and json.loads(message)["type"] in ("reply_end", "error"):
                return

    reader = threading.Thread(target=receive, daemon=True)
    reader.start()

    t0 = time.perf_counter()
    speech_end = t0 + (speech_end_index + 1) * CHUNK_S  # the moment the child stops talking
    for i in range(0, len(signal), CHUNK_BYTES):
        time.sleep(max(0.0, t0 + (i // CHUNK_BYTES) * CHUNK_S - time.perf_counter()))
        ws.send(signal[i : i + CHUNK_BYTES])
    reader.join(timeout=60)

    first_audio = end = None
    while not events.empty():
        stamp, message = events.get()
        if isinstance(message, bytes) and first_audio is None:
            first_audio = stamp
        elif isinstance(message, str) and json.loads(message)["type"] == "reply_end":
            end = stamp
    if first_audio is None or end is None:
        raise RuntimeError("no complete reply received")
    return {
        "ttfa_client_ms": (first_audio - speech_end) * 1000,
        "reply_end_ms": (end - speech_end) * 1000,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="ws://localhost:8000/ws")
    parser.add_argument("--http", default="http://localhost:8000")
    parser.add_argument("--token", default="change-me")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--samples", type=Path, default=ROOT / "server" / "tests" / "samples")
    parser.add_argument("--server-log", type=Path, default=ROOT / "server" / "logs" / "turns.jsonl")
    parser.add_argument("--label", default="pc")
    args = parser.parse_args()

    files = sorted(args.samples.glob("q*.wav"))
    if not files:
        raise SystemExit(f"no q*.wav files in {args.samples} (run server/scripts/make_samples.py)")
    questions = {p.name: read_wav_pcm(p) for p in files}
    info = httpx.get(f"{args.http}/health", timeout=10).json()

    rows = []
    with connect(f"{args.url}?token={args.token}", max_size=None) as ws:
        print(f"warm-up turn ({info})")
        run_turn(ws, questions[files[0].name])
        log_start = len(ws_log_lines(args.server_log))

        for run in range(1, args.repeats + 1):
            for name, pcm in questions.items():
                rows.append({"run": run, "file": name, **run_turn(ws, pcm)})
            print(f"run {run}/{args.repeats} done")

    server = ws_log_lines(args.server_log)[log_start:]
    if len(server) == len(rows):
        for row, logged in zip(rows, server, strict=True):
            row["ttfa_server_ms"] = logged["ttfa_ms"]
    else:
        print(f"warning: {len(server)} server log lines for {len(rows)} turns, server times skipped")
        for row in rows:
            row["ttfa_server_ms"] = float("nan")

    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_dir = ROOT / "benchmarks" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    base = out_dir / f"phase2_{args.label}_{stamp}"
    with base.with_suffix(".csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["run", "file", *COLUMNS])
        writer.writeheader()
        writer.writerows(rows)

    def stat(fn, key: str) -> float:
        values = [r[key] for r in rows if r[key] == r[key]]  # drop NaN
        return round(fn(values), 1) if values else float("nan")

    summary = {
        "label": args.label,
        "server": info,
        "machine": {"cpu": platform.processor(), "os": platform.platform(), "python": platform.python_version()},
        "turns": len(rows),
        "median_ms": {k: stat(statistics.median, k) for k in COLUMNS},
        "p95_ms": {k: stat(lambda v: percentile(v, 95), k) for k in COLUMNS},
    }
    base.with_suffix(".json").write_text(json.dumps(summary, indent=2))

    print(f"\n{len(rows)} turns, results in {base.name}.csv / .json")
    print(f"{'measure':<18}{'median ms':>12}{'p95 ms':>12}")
    for k in COLUMNS:
        print(f"{k:<18}{summary['median_ms'][k]:>12}{summary['p95_ms'][k]:>12}")


if __name__ == "__main__":
    main()
