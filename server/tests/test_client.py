"""Pretends to be the doll: sends a WAV file to the server and saves the spoken reply.

Usage:  python tests/test_client.py tests/samples/q01.wav [--url http://localhost:8000] [--token ...]
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", type=Path)
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--token", default="change-me")
    parser.add_argument("--out", type=Path, default=Path("reply.wav"))
    args = parser.parse_args()

    start = time.perf_counter()
    r = httpx.post(
        f"{args.url}/talk",
        content=args.wav.read_bytes(),
        headers={"Authorization": f"Bearer {args.token}"},
        timeout=120,
    )
    wall_ms = (time.perf_counter() - start) * 1000
    if r.status_code != 200:
        raise SystemExit(f"server answered {r.status_code}: {r.text}")

    args.out.write_bytes(r.content)
    print(f"reply saved to {args.out} ({len(r.content)} bytes)")
    print(f"round trip: {wall_ms:.0f} ms")
    print("server timings:", json.dumps(json.loads(r.headers["x-timings"])))


if __name__ == "__main__":
    main()
