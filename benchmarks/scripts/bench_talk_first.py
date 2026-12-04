"""Latency of the talk-first mode with the REAL models: a short scripted visit, turn by turn.

The child's sentences are spoken by Piper (the doll's own voice engine), so this measures the server,
not speech recognition on a child's voice. For each turn: what was heard, what the doll said, and
stt / first token / first audio (ttfa = from the end of the child's speech to the first sound ready).
The child really waits ttfa + the end-of-speech silence (VAD_END_SILENCE_MS, 700 ms).

Usage:  python benchmarks/scripts/bench_talk_first.py [--profile pc|small] [--rounds 3]
"""

from __future__ import annotations

import argparse
import json
import statistics
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

VISIT = [
    "I have a dog called Max.",
    "He likes to run in the park.",
    "I want to play questions with you.",  # starts the game (said this way in the first voice test)
    "Hmm, let me think.",  # thinking out loud: not a wrong try
    "Okay, can I ask a question?",
    "Why is the sky blue?",  # answered, then back to the quiz question
    "Can you stop the question game?",
    "What is your favourite colour?",
    "Bye.",
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", choices=["small", "pc"], default="pc")
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()

    from doll_server.config import Settings
    from doll_server.main import build_conversation, open_database

    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        s = Settings(model_profile=args.profile, tutor_mode="talk_first", db_path=Path(tmp) / "t.db", _env_file=None)
        db = open_database(s)
        conv = build_conversation(s, db)
        conv.warm_up()
        tts = conv._tts  # the doll's voice reads the child's lines
        for r in range(args.rounds):
            opening = " ".join(x.text for x in conv.start_session())  # the wake word: resets and greets
            print(f"\n--- round {r + 1} ---\nDOLL: {opening}")
            for line in VISIT:
                pcm = tts.synthesize(line)
                turn = conv.stream(pcm, tts.sample_rate)
                said = [sentence.text for sentence in turn]
                t = turn.timings
                rows.append({"round": r + 1, "child": line, "heard": turn.transcript, "doll": " ".join(said),
                             "stt_ms": t.stt_ms, "llm_first_token_ms": t.llm_first_token_ms, "ttfa_ms": t.ttfa_ms,
                             "total_ms": t.total_ms})  # fmt: skip
                print(f"CHILD: {line!r} (heard {turn.transcript!r})\nDOLL : {' '.join(said)}\n"
                      f"       stt {t.stt_ms:.0f} ms, first token {t.llm_first_token_ms or 0:.0f} ms, "
                      f"first audio {t.ttfa_ms:.0f} ms")
        db.close()

    def pct(values, q):
        values = sorted(values)
        return values[min(len(values) - 1, round(q * (len(values) - 1)))]

    talk = [r["ttfa_ms"] for r in rows if (r["llm_first_token_ms"] or 0) > 50]  # turns that used the model
    ttfa = [r["ttfa_ms"] for r in rows]
    summary = {
        "profile": args.profile,
        "turns": len(rows),
        "ttfa_median_ms_all": round(statistics.median(ttfa)),
        "ttfa_p95_ms_all": round(pct(ttfa, 0.95)),
        "ttfa_median_ms_talking": round(statistics.median(talk)),
        "ttfa_p95_ms_talking": round(pct(talk, 0.95)),
        "felt_wait_median_ms_talking": round(statistics.median(talk)) + 700,
    }
    out = ROOT / "benchmarks" / "results" / f"talk_first_{args.profile}_{datetime.now():%Y%m%d-%H%M%S}.json"
    out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"saved {out.name}")


if __name__ == "__main__":
    main()
