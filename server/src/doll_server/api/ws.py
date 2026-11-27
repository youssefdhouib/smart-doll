"""Phase 2: WebSocket /ws streams audio in and the spoken reply out, sentence by sentence.

Doll -> server:  text {"type":"hello"|"start"|"end"}   binary = 16 kHz 16-bit mono PCM chunks
Server -> doll:  text {"type":"ready"|"thinking"|"reply_start"|"reply_end"|"idle"|"error"}   binary = reply PCM

The server decides when the child has stopped speaking (core/endpointing.py), so the doll just
streams the microphone. Details and examples: docs/protocol.md.
"""

from __future__ import annotations

import json
import logging
import secrets
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from ..config import Settings
from ..core.audio import SAMPLE_RATE, duration_s
from ..core.conversation import Conversation
from ..core.endpointing import EndOfSpeechDetector
from .http import append_turn_log

log = logging.getLogger("doll_server.ws")

REPLY_CHUNK_BYTES = 2048  # 64 ms of audio per frame: small enough for the doll's buffer


def build_ws_router(conversation: Conversation, settings: Settings) -> APIRouter:
    router = APIRouter()

    def new_detector() -> EndOfSpeechDetector:
        return EndOfSpeechDetector(
            min_rms=settings.vad_min_rms,
            end_silence_ms=settings.vad_end_silence_ms,
            no_speech_ms=settings.vad_no_speech_ms,
            max_ms=int(settings.max_audio_seconds * 1000),
        )

    @router.websocket("/ws")
    async def talk(websocket: WebSocket) -> None:
        if not _authorised(websocket, settings.doll_token):
            await websocket.close(code=1008)  # policy violation: wrong or missing token
            return
        await websocket.accept()

        detector = new_detector()
        audio = bytearray()
        silent_turns = 0  # turns in a row where nobody spoke
        idle = False  # after too many silent turns we stop answering until the doll says "start"

        async def run_turn() -> None:
            nonlocal silent_turns, idle
            pcm = bytes(audio)
            audio.clear()
            detector.reset()
            if not pcm:
                return
            silent_turns = 0 if await _reply(websocket, conversation, pcm, settings) else silent_turns + 1
            if silent_turns >= settings.max_silent_turns:
                await websocket.send_json({"type": "idle"})
                idle = True

        try:
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    break
                if (data := message.get("bytes")) is not None:
                    if idle:
                        continue
                    audio += data
                    if detector.feed(data):
                        await run_turn()
                elif (text := message.get("text")) is not None:
                    kind = _message_type(text)
                    if kind == "hello":
                        await websocket.send_json({"type": "ready"})
                    elif kind == "start":
                        audio.clear()
                        detector.reset()
                        silent_turns, idle = 0, False
                    elif kind == "end" and not idle:
                        await run_turn()
        except WebSocketDisconnect:
            pass

    return router


def _authorised(websocket: WebSocket, token: str) -> bool:
    """The token comes as 'Authorization: Bearer ...' or as ?token=... (browsers, quick tests)."""
    header = websocket.headers.get("authorization", "")
    given = header.removeprefix("Bearer ") if header.startswith("Bearer ") else websocket.query_params.get("token", "")
    return secrets.compare_digest(given, token)


def _message_type(text: str) -> str:
    try:
        value: Any = json.loads(text)
    except json.JSONDecodeError:
        return ""
    return str(value.get("type", "")) if isinstance(value, dict) else ""


async def _reply(
    websocket: WebSocket, conversation: Conversation, pcm: bytes, settings: Settings
) -> bool:
    """Run one turn and stream its audio out. Always leaves the connection usable.

    Returns False when the child said nothing (so the caller can stop nagging after a while).
    """
    await websocket.send_json({"type": "thinking"})
    turn = conversation.stream(pcm, SAMPLE_RATE)
    sentences = iter(turn)
    started = False
    try:
        while (sentence := await run_in_threadpool(next, sentences, None)) is not None:
            if not started:
                await websocket.send_json({"type": "reply_start", "sample_rate": SAMPLE_RATE})
                started = True
            for i in range(0, len(sentence.audio), REPLY_CHUNK_BYTES):
                await websocket.send_bytes(sentence.audio[i : i + REPLY_CHUNK_BYTES])
        await websocket.send_json({"type": "reply_end"})
        append_turn_log(
            settings.logs_dir / "turns.jsonl",
            {"mode": "ws", "audio_s": round(duration_s(pcm), 2), **turn.timings.as_dict()},
        )
        return bool(turn.transcript)
    except WebSocketDisconnect:
        raise
    except Exception:
        log.exception("streamed turn failed")
        try:
            await websocket.send_json({"type": "error", "message": "speech engine unavailable"})
        except (WebSocketDisconnect, RuntimeError):
            pass  # the doll is already gone: nothing to tell it
        return True  # an engine failure is not the child's silence
    finally:
        await run_in_threadpool(sentences.close)  # frees the model even if the doll vanished
