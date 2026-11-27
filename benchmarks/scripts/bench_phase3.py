"""Phase 3 benchmarks for the tutor (run from the server folder's virtual environment).

  accuracy    does the tutor judge answers correctly?  text only, and with real speech in the loop
              (Piper voice -> Whisper -> checker) for both Whisper models
  adaptation  do virtual children of different ability get easier / harder questions?
  latency     time to first sound of a tutor turn: language-model feedback vs ready-made sentences

Usage:
    python benchmarks/scripts/bench_phase3.py accuracy
    python benchmarks/scripts/bench_phase3.py adaptation
    python benchmarks/scripts/bench_phase3.py latency --profile pc --pause 3
    python benchmarks/scripts/bench_phase3.py latency --profile small --cpu --no-llm-feedback
Results are saved in benchmarks/results/.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "server"
OUT = ROOT / "benchmarks" / "results"
KINDS = {"n": "number", "w": "word"}


def save(name: str, payload: dict) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{name}_{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"saved {path.name}")
    return path


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(pct / 100 * (len(ordered) - 1)))]


# ---- accuracy ---------------------------------------------------------------------------------


def accuracy() -> None:
    from doll_server.config import Settings
    from doll_server.core.audio import SAMPLE_RATE, resample_pcm16
    from doll_server.engines.piper_tts import PiperTTS
    from doll_server.engines.whisper_stt import WhisperSTT
    from doll_server.tutor.checker import check_answer

    rows = json.loads((SERVER / "tests" / "data" / "labelled_answers.json").read_text(encoding="utf-8"))["rows"]
    settings = Settings(_env_file=None)

    def score(judge) -> dict:
        wrong, tp, tn, fp, fn = [], 0, 0, 0, 0
        for kind, accepted, said, label in rows:
            got = judge(kind, accepted, said)
            tp += got and label == 1
            tn += (not got) and label == 0
            fp += got and label == 0
            fn += (not got) and label == 1
            if got != bool(label):
                wrong.append({"accepted": accepted, "said": said, "label": label})
        n = len(rows)
        return {
            "answers": n,
            "accuracy_pct": round(100 * (tp + tn) / n, 1),
            "wrong_accepted": int(fp),
            "right_rejected": int(fn),
            "mistakes": wrong,
        }

    result = {"text_only": score(lambda k, a, s: check_answer(s, KINDS[k], tuple(a.split("|"))).correct)}
    print("text only:", {k: v for k, v in result["text_only"].items() if k != "mistakes"})

    tts = PiperTTS(settings.models_dir / "piper" / "en_US-lessac-medium.onnx")
    audio = {}
    for kind, accepted, said, label in rows:
        if said.strip():
            audio[said] = resample_pcm16(tts.synthesize(said), tts.sample_rate, SAMPLE_RATE)

    for model in ("tiny.en", "base.en"):
        stt = WhisperSTT(model, settings.models_dir / "whisper")
        for use_hotwords in (False, True):  # hotwords = the answers the tutor expects (it knows the question)
            heard: dict[tuple[str, str], str] = {}

            def judge(kind: str, accepted: str, said: str, stt=stt, heard=heard, use=use_hotwords) -> bool:
                if not said.strip():
                    return False  # silence: nothing to recognise, nothing accepted
                answers = tuple(accepted.split("|"))
                if (said, accepted) not in heard:
                    heard[(said, accepted)] = stt.transcribe(audio[said], SAMPLE_RATE, answers if use else ())
                return check_answer(heard[(said, accepted)], KINDS[kind], answers).correct

            name = f"speech_{model}{'_hotwords' if use_hotwords else ''}"
            result[name] = score(judge)
            print(name, {k: v for k, v in result[name].items() if k != "mistakes"})
    save("phase3_accuracy", result)


# ---- adaptation -------------------------------------------------------------------------------


def adaptation() -> None:
    from doll_server.storage.db import Database
    from doll_server.tutor import elo
    from doll_server.tutor.questions import QuestionBank
    from doll_server.tutor.session import TutorResponder

    result = {}
    for name, ability in [("weak", 900), ("average", 1150), ("strong", 1400)]:
        rng = random.Random(42)
        db = Database()
        db.seed_from_file(SERVER / "data" / "questions_seed.json")
        tutor = TutorResponder(db, QuestionBank(db, rng), None, child_name=name, rng=rng)
        list(tutor.reply("hello"))  # starts the lesson
        levels, answered = [], 0
        while answered < 150:
            q = tutor.current_question
            p = elo.expected_score(ability, q.difficulty)
            right_first = rng.random() < p
            right_second = rng.random() < min(0.95, p + 0.3)  # a hint helps
            wanted = q.answers[0]
            levels.append(q.level)
            before = len(db.recent_question_ids(tutor._child, 1000))
            list(tutor.reply(wanted if right_first else "banana"))
            if tutor.current_question is q:  # wrong: a hint was given, the child tries once more
                list(tutor.reply(wanted if right_second else "banana"))
            answered += len(db.recent_question_ids(tutor._child, 1000)) - before
        ratings = {s: round(db.rating(tutor._child, s)[0]) for s in ("math", "reading", "science")}
        result[name] = {
            "true_ability": ability,
            "mean_level_first_30": round(statistics.mean(levels[:30]), 2),
            "mean_level_last_50": round(statistics.mean(levels[-50:]), 2),
            "levels_asked_last_50": dict(sorted(Counter(levels[-50:]).items())),
            "final_ratings": ratings,
            "mean_final_rating": round(statistics.mean(ratings.values())),
        }
        print(name, result[name])
    save("phase3_adaptation", result)


# ---- latency ----------------------------------------------------------------------------------


def latency(args: argparse.Namespace) -> None:
    from doll_server.config import Settings
    from doll_server.core.audio import SAMPLE_RATE, resample_pcm16
    from doll_server.core.conversation import Conversation
    from doll_server.engines.ollama_llm import OllamaLLM
    from doll_server.engines.piper_tts import PiperTTS
    from doll_server.engines.whisper_stt import WhisperSTT
    from doll_server.storage.db import Database
    from doll_server.tutor.questions import QuestionBank
    from doll_server.tutor.safety import make_filter
    from doll_server.tutor.session import TutorResponder

    s = Settings(model_profile=args.profile, llm_num_gpu=0 if args.cpu else None, _env_file=None)
    stt = WhisperSTT(s.stt_model, s.models_dir / "whisper")
    llm = OllamaLLM(s.llm_model, s.ollama_host, max_tokens=s.llm_max_tokens, num_gpu=s.llm_num_gpu)
    tts = PiperTTS(s.models_dir / "piper" / f"{s.tts_voice}.onnx")
    db = Database()
    db.seed_from_file(SERVER / "data" / "questions_seed.json")
    rng = random.Random(1)
    tutor = TutorResponder(db, QuestionBank(db, rng), None if args.no_llm_feedback else llm, rng=rng)
    conversation = Conversation(stt, llm, tts, responder=tutor, sentence_filter=make_filter())

    def child_says(text: str) -> bytes:
        speech = resample_pcm16(tts.synthesize(text), tts.sample_rate, SAMPLE_RATE)
        return bytes(int(SAMPLE_RATE * 0.3) * 2) + speech + bytes(int(SAMPLE_RATE * 0.7) * 2)

    def turn(text: str) -> dict[str, float]:
        streamed = conversation.stream(child_says(text), SAMPLE_RATE)
        for _ in streamed:
            pass
        return streamed.timings.as_dict()

    conversation.warm_up()  # what the server does at startup: models are loaded before the first child
    list(conversation.start_session())  # the doll greets and asks the first question
    turn(tutor.current_question.answers[0])  # one answer turn, not measured
    rows = []
    for _ in range(args.turns):
        time.sleep(args.pause)
        question = tutor.current_question
        rows.append(turn(question.answers[0]))  # always a right answer: praise + next question

    label = f"{args.profile}{'_cpu' if args.cpu else ''}_{'templates' if args.no_llm_feedback else 'llm'}"
    keys = ["stt_ms", "llm_first_token_ms", "tts_ms", "ttfa_ms", "total_ms"]
    summary = {
        "label": label,
        "turns": len(rows),
        "pause_s": args.pause,
        "median_ms": {k: round(statistics.median(r[k] for r in rows), 1) for k in keys},
        "p95_ms": {k: round(percentile([r[k] for r in rows], 95), 1) for k in keys},
    }
    print(json.dumps(summary, indent=2))
    save(f"phase3_latency_{label}", {**summary, "rows": rows})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="what", required=True)
    sub.add_parser("accuracy")
    sub.add_parser("adaptation")
    lat = sub.add_parser("latency")
    lat.add_argument("--profile", choices=["small", "pc"], default="pc")
    lat.add_argument("--cpu", action="store_true", help="language model on the CPU only")
    lat.add_argument("--no-llm-feedback", action="store_true", help="ready-made sentences only")
    lat.add_argument("--turns", type=int, default=30)
    lat.add_argument("--pause", type=float, default=3.0, help="rest between turns (the GPU idles)")
    args = parser.parse_args()
    {"accuracy": accuracy, "adaptation": adaptation}.get(args.what, lambda: latency(args))()


if __name__ == "__main__":
    main()
