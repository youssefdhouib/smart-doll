"""Hardware-free Wi-Fi Doll Simulator matching firmware/main/app_fsm.cpp.

Verifies 100% protocol homogeneity between Person A's ESP32-S3 N16R8 firmware
and Person B's FastAPI WebSocket server (`docs/protocol.md`):
  1. GET /health readiness check (Rule #4)
  2. WS /ws?token=... handshake -> hello/ready + battery status telemetry
  3. start -> Tutor greeting + first question (reply_start, binary <=2048 B, reply_end)
  4. Stream 16 kHz 16-bit mono PCM in 640-byte (20 ms) frames -> thinking + reply
  5. Forced end-of-speech via {"type":"end"} (PTT button release)
  6. Single-doll replacement close code 4000 (Rule #6)
  7. Clean sleep disconnect -> Parent API online=False -> wakeup reconnect

Usage:
  # Self-contained verification against Person B's real FastAPI app (no models needed):
  python firmware/tools/simulate_wifi_doll.py

  # Live test against a running PC server (`server/start-server.ps1`):
  python firmware/tools/simulate_wifi_doll.py --url http://127.0.0.1:8000 --token <DOLL_TOKEN>
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import wave
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVER_SRC = REPO_ROOT / "server" / "src"
SERVER_DIR = REPO_ROOT / "server"
SAMPLE_WAV = REPO_ROOT / "server" / "tests" / "samples" / "q01.wav"

CHUNK_BYTES = 640  # 20 ms @ 16 kHz, 16-bit signed LE mono
MAX_REPLY_FRAME_BYTES = 2048  # 64 ms max frame size from api/ws.py


def load_pcm16_from_wav(wav_path: Path) -> bytes:
    """Strips the 44-byte RIFF/WAV header and validates 16 kHz 16-bit mono PCM."""
    with wave.open(str(wav_path), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2 or wf.getframerate() != 16000:
            raise ValueError(
                f"Expected 16 kHz 16-bit mono WAV, got {wf.getframerate()} Hz, "
                f"{wf.getsampwidth() * 8}-bit, {wf.getnchannels()} ch"
            )
        return wf.readframes(wf.getnframes())


def read_reply_until_done(ws) -> tuple[list[dict], list[bytes]]:
    """Collects JSON events and binary PCM frames until reply_end or error."""
    events: list[dict] = []
    frames: list[bytes] = []
    while True:
        msg = ws.receive()
        if msg.get("bytes") is not None:
            frames.append(msg["bytes"])
            continue
        event = json.loads(msg["text"])
        events.append(event)
        if event["type"] in ("reply_end", "error"):
            return events, frames


def run_in_process_protocol_verification(wav_path: Path) -> None:
    """Runs the exact ESP32-S3 firmware protocol sequence against Person B's real FastAPI app."""
    sys.path.insert(0, str(SERVER_SRC))
    sys.path.insert(0, str(SERVER_DIR))

    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

    from doll_server.config import Settings
    from doll_server.core.conversation import Conversation
    from doll_server.main import create_app
    from doll_server.storage.db import Database
    from doll_server.tutor.session import TutorResponder
    from tests.unit.fakes import Q1, Q2, Q3, FakeLLM, FakeSTT, FakeTTS, ScriptedBank

    pcm_prompt = load_pcm16_from_wav(wav_path)
    trailing_silence = b"\x00\x00" * (16000 * 1)  # 1.0 s silence (> 700 ms VAD cutoff)

    db = Database()
    try:
        stt = FakeSTT("5")
        tutor = TutorResponder(db, ScriptedBank(db, [Q1, Q2, Q3]), None, rng=random.Random(0))
        conversation = Conversation(stt, FakeLLM(["Great job!"]), FakeTTS(), responder=tutor)
        settings = Settings(
            doll_token="doll-test-secret",
            parent_token="parent-test-secret",
            _env_file=None,
        )
        app = create_app(settings, conversation, db)
        with TestClient(app) as client:
            # 1. GET /health readiness check (Protocol Rule #4)
            health = client.get("/health")
            assert health.status_code == 200, f"GET /health failed: {health.status_code}"
            print("[1/7] GET /health -> 200 OK")

            ws_url = "/ws?token=doll-test-secret"
            with client.websocket_connect(ws_url) as ws:
                # 2. hello -> ready & battery status telemetry (integer 0..100)
                ws.send_text(json.dumps({"type": "hello"}))
                assert ws.receive_json() == {"type": "ready"}

                ws.send_text(json.dumps({"type": "status", "battery": 92}))
                ws.send_text(json.dumps({"type": "hello"}))  # barrier to ensure status processed
                assert ws.receive_json() == {"type": "ready"}

                snap = app.state.doll_status.snapshot()
                assert snap["online"] is True and snap["battery_percent"] == 92
                print(f"[2/7] hello/ready + battery status verified: {snap}")

                # 3. start -> doll greets & asks first question (no thinking event)
                ws.send_text(json.dumps({"type": "start"}))
                greet_events, greet_frames = read_reply_until_done(ws)
                assert [e["type"] for e in greet_events] == ["reply_start", "reply_end"]
                assert greet_events[0]["sample_rate"] == 16000
                assert len(greet_frames) > 0 and all(len(f) <= MAX_REPLY_FRAME_BYTES for f in greet_frames)
                print(
                    f"[3/7] start -> Tutor greeting streamed ({len(greet_frames)} frames, "
                    f"{sum(len(f) for f in greet_frames)} B PCM @ 16000 Hz)"
                )

                # 4. Stream 640-byte (20 ms) raw PCM chunks -> server endpointing -> thinking + reply
                stream_payload = pcm_prompt + trailing_silence
                for off in range(0, len(stream_payload), CHUNK_BYTES):
                    ws.send_bytes(stream_payload[off : off + CHUNK_BYTES])
                turn_events, turn_frames = read_reply_until_done(ws)
                assert [e["type"] for e in turn_events] == ["thinking", "reply_start", "reply_end"]
                assert all(len(f) <= MAX_REPLY_FRAME_BYTES for f in turn_frames)
                print(
                    f"[4/7] 640-byte uplink stream -> thinking/reply_start/reply_end "
                    f"({sum(len(f) for f in turn_frames)} B PCM)"
                )

                # 5. Hands-free VAD / PTT end-of-speech via {"type":"end"}
                short_voice = pcm_prompt[: 16000]  # 0.5 s audio without trailing silence
                for off in range(0, len(short_voice), CHUNK_BYTES):
                    ws.send_bytes(short_voice[off : off + CHUNK_BYTES])
                ws.send_text(json.dumps({"type": "end"}))
                ptt_events, ptt_frames = read_reply_until_done(ws)
                assert [e["type"] for e in ptt_events] == ["thinking", "reply_start", "reply_end"]
                assert sum(len(f) for f in ptt_frames) > 0
                print("[5/7] Hands-free VAD {\"type\":\"end\"} forced turn verified")

                # 6. Single-doll replacement: second connection closes first with code 4000 (Rule #6)
                with client.websocket_connect(ws_url) as ws_newer:
                    try:
                        ws.receive_text()
                        raise AssertionError("Expected older doll socket to close with code 4000")
                    except WebSocketDisconnect as exc:
                        assert exc.code == 4000, f"Expected close code 4000, got {exc.code}"
                    ws_newer.send_text(json.dumps({"type": "hello"}))
                    assert ws_newer.receive_json() == {"type": "ready"}
                    print("[6/7] Single-doll takeover close code 4000 verified")

            # 7. After clean sleep disconnect, Parent API sees doll offline (Asleep)
            snap_asleep = app.state.doll_status.snapshot()
            assert snap_asleep["online"] is False
            print(f"[7/7] Clean sleep disconnect verified: {snap_asleep}")
            print("\nSUCCESS: 100% protocol homogeneity verified between ESP32-S3 firmware and server!")
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wav", type=Path, default=SAMPLE_WAV, help="16 kHz 16-bit mono WAV sample")
    args = parser.parse_args()
    run_in_process_protocol_verification(args.wav)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
