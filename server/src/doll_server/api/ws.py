"""Phase 2: WebSocket /ws streams audio in and the spoken reply out, sentence by sentence.

Doll -> server:  text {"type":"hello"|"start"|"end"|"status"}   binary = 16 kHz 16-bit mono PCM chunks
Server -> doll:  text {"type":"ready"|"thinking"|"reply_start"|"reply_end"|"idle"|"error"}   binary = reply PCM

The server decides when the child has stopped speaking (core/endpointing.py), so the doll just
streams the microphone. Details and examples: docs/protocol.md.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from ..config import Settings
from ..core.audio import SAMPLE_RATE, duration_s
from ..core.conversation import Conversation, StreamedTurn
from ..core.endpointing import EndOfSpeechDetector
from ..debug_trace import DebugTrace, make_test_beep_pcm
from ..doll_status import DollStatus
from .http import append_turn_log

log = logging.getLogger("doll_server.ws")

REPLY_CHUNK_BYTES = 2048  # 64 ms of audio per frame: small enough for the doll's buffer

_pc_speaker: Any = None  # created on first use when PC_SPEAKER=true


def _get_pc_speaker(settings: Settings) -> Any:
    """The PC-speaker player, or None when PC_SPEAKER is off (the normal case)."""
    global _pc_speaker
    if not settings.pc_speaker:
        return None
    if _pc_speaker is None:
        from ..pc_speaker import PcSpeaker

        _pc_speaker = PcSpeaker(SAMPLE_RATE, effect_amount=settings.pc_speaker_effect)
        log.info("PC speaker is ON (toy-speaker effect %.2f): replies also play on this PC", settings.pc_speaker_effect)
    return _pc_speaker


REPLACED = 4000  # close code: another connection from the doll took over this one


def build_ws_router(
    conversation: Conversation,
    settings: Settings,
    status: DollStatus | None = None,
    trace: DebugTrace | None = None,
) -> APIRouter:
    router = APIRouter()
    status = status or DollStatus()
    current: list[WebSocket] = []  # the one live connection (there is one doll)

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

        # One doll: a new connection replaces an old one that may be dead (Wi-Fi lost, battery out) but not noticed yet.
        for old in current:
            with contextlib.suppress(Exception):
                await old.close(code=REPLACED)
        current[:] = [websocket]
        status.connect()
        send_lock = asyncio.Lock()

        async def send_test_beep() -> dict[str, Any]:
            pcm = make_test_beep_pcm(SAMPLE_RATE)
            turn_id = trace.start_turn("beep") if trace is not None else 0
            frames = 0
            async with send_lock:
                await websocket.send_json({"type": "reply_start", "sample_rate": SAMPLE_RATE})
                for i in range(0, len(pcm), REPLY_CHUNK_BYTES):
                    await websocket.send_bytes(pcm[i : i + REPLY_CHUNK_BYTES])
                    frames += 1
                await websocket.send_json({"type": "reply_end"})
            if trace is not None:
                trace.finish_turn(
                    turn_id,
                    transcript="(manual speaker test beep)",
                    heard=True,
                    sentences=["440 Hz -> 660 Hz -> 880 Hz test chime"],
                    reply_text="440 Hz -> 660 Hz -> 880 Hz test chime",
                    reply_pcm=pcm,
                    ws_frames=frames,
                    timings={"stt_ms": 0.0, "llm_first_token_ms": 0.0, "llm_ms": 0.0, "tts_ms": 0.0, "ttfa_ms": 0.0, "total_ms": 0.0},
                )
            return {"sent": True, "turn_id": turn_id, "bytes": len(pcm), "frames": frames, "sample_rate": SAMPLE_RATE}

        async def send_gain(percent: int) -> dict[str, Any]:
            clamped = max(5, min(100, int(percent)))
            async with send_lock:
                await websocket.send_json({"type": "gain", "percent": clamped})
            if trace is not None:
                trace.set_speaker_gain_percent(clamped)
                trace.add_event("gain", f"Set ESP32 speaker gain to {clamped}%")
            return {"percent": clamped}

        if trace is not None:
            trace.set_beep_sender(send_test_beep)
            trace.set_gain_sender(send_gain)
            trace.add_event("ws", "Doll WebSocket connected")

        detector = new_detector()
        audio = bytearray()
        silent_turns = 0  # turns in a row where nobody spoke
        idle = False  # after too many silent turns we stop answering until the doll says "start"

        async def run_turn(trigger: str = "vad") -> None:
            nonlocal silent_turns, idle
            pcm = bytes(audio)
            audio.clear()
            detector.reset()
            if not pcm:
                return
            if trace is not None:
                trace.add_event("turn", f"Audio burst ended by {trigger} ({len(pcm)} B, {duration_s(pcm):.2f}s)")
            turn = conversation.stream(pcm, SAMPLE_RATE)
            async with send_lock:
                heard = await _stream(
                    websocket, turn, settings, duration_s(pcm), announce=True, trace=trace, input_pcm=pcm
                )
            silent_turns = 0 if heard else silent_turns + 1
            goodbye = heard and conversation.said_goodbye
            if goodbye or silent_turns >= settings.max_silent_turns:
                # "idle" = the doll goes to sleep (Wi-Fi off) after the reply, until "Hey Jarvis"
                async with send_lock:
                    await websocket.send_json({"type": "idle"})
                if trace is not None:
                    reason = "the child said goodbye" if goodbye else f"{silent_turns} silent turns"
                    trace.add_event("ws", f"Sent idle after {reason}")
                idle = True

        try:
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    break
                status.touch()
                if (data := message.get("bytes")) is not None:
                    if idle:
                        continue
                    audio += data
                    if detector.feed(data):
                        await run_turn("server_vad")
                elif (text := message.get("text")) is not None:
                    kind = _message_type(text)
                    if kind == "hello":
                        async with send_lock:
                            await websocket.send_json({"type": "ready"})
                        if trace is not None:
                            trace.add_event("ws", "hello -> ready")
                    elif kind == "start":
                        audio.clear()
                        detector.reset()
                        silent_turns, idle = 0, False
                        if trace is not None:
                            trace.add_event("ws", "Doll sent start -> beginning lesson opening")
                        # a new lesson begins: the doll speaks first (greeting + question in tutor mode)
                        async with send_lock:
                            await _stream(
                                websocket, conversation.start_session(), settings, 0.0, announce=False, trace=trace
                            )
                    elif kind == "end" and not idle:
                        await run_turn("doll_end")
                    elif kind == "status":
                        status.set_battery(_battery(text))
                        if trace is not None and (report := _debug_report(text)) is not None:
                            trace.record_esp32_report(report)
        except WebSocketDisconnect:
            pass
        finally:
            if current and current[0] is websocket:  # a replaced connection must not mark the new one offline
                current.clear()
                status.disconnect()
                if trace is not None:
                    trace.set_beep_sender(None)
                    trace.set_gain_sender(None)
                    trace.add_event("ws", "Doll WebSocket disconnected")

    return router


def _authorised(websocket: WebSocket, token: str) -> bool:
    """The token comes as 'Authorization: Bearer ...' or as ?token=... (browsers, quick tests)."""
    header = websocket.headers.get("authorization", "")
    given = header.removeprefix("Bearer ") if header.startswith("Bearer ") else websocket.query_params.get("token", "")
    return secrets.compare_digest(given, token)


def _battery(text: str) -> Any:
    """The battery level in a {"type":"status","battery":87} message, or None."""
    try:
        value: Any = json.loads(text)
    except json.JSONDecodeError:
        return None
    return value.get("battery") if isinstance(value, dict) else None


def _debug_report(text: str) -> dict[str, Any] | None:
    """Optional ESP32 speaker telemetry attached to a status message: {"type":"status","battery":100,"debug":{...}}."""
    try:
        value: Any = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(value, dict) and isinstance(value.get("debug"), dict):
        return value["debug"]
    return None


def _message_type(text: str) -> str:
    try:
        value: Any = json.loads(text)
    except json.JSONDecodeError:
        return ""
    return str(value.get("type", "")) if isinstance(value, dict) else ""


async def _stream(
    websocket: WebSocket,
    turn: StreamedTurn,
    settings: Settings,
    audio_s: float,
    announce: bool,
    trace: DebugTrace | None = None,
    input_pcm: bytes = b"",
) -> bool:
    """Send a turn's sentences as audio. Always leaves the connection usable.

    announce: tell the doll "thinking" first (an answer to the child); the doll's own opening has no wait.
    Returns False when the child said nothing (so the caller can stop nagging after a while).
    """
    turn_id = trace.start_turn("ws" if announce else "ws_open", input_pcm) if trace is not None else 0
    if announce:
        await websocket.send_json({"type": "thinking"})
    pc_speaker = _get_pc_speaker(settings)
    sentences = iter(turn)
    started = False
    sent_pcm = bytearray()
    spoken_sentences: list[str] = []
    ws_frames = 0
    try:
        while (sentence := await run_in_threadpool(next, sentences, None)) is not None:
            if not started:
                await websocket.send_json({"type": "reply_start", "sample_rate": SAMPLE_RATE})
                started = True
            spoken_sentences.append(sentence.text)
            if trace is not None:
                sent_pcm.extend(sentence.audio)
            if pc_speaker is not None:
                pc_speaker.play(sentence.audio)
            for i in range(0, len(sentence.audio), REPLY_CHUNK_BYTES):
                await websocket.send_bytes(sentence.audio[i : i + REPLY_CHUNK_BYTES])
                ws_frames += 1
        if started:
            if pc_speaker is not None:
                # Hold reply_end until the PC has finished talking, so the doll's mic does not record it.
                await run_in_threadpool(pc_speaker.wait_idle)
            await websocket.send_json({"type": "reply_end"})
            append_turn_log(
                settings.logs_dir / "turns.jsonl",
                {"mode": "ws" if announce else "ws_open", "audio_s": round(audio_s, 2), **turn.timings.as_dict()},
            )
        heard = bool(turn.transcript) or not announce
        if trace is not None:
            trace.finish_turn(
                turn_id,
                transcript=turn.transcript,
                heard=heard,
                sentences=spoken_sentences,
                reply_text=turn.spoken_text,
                reply_pcm=bytes(sent_pcm),
                ws_frames=ws_frames,
                timings=turn.timings.as_dict(),
            )
        return heard
    except WebSocketDisconnect:
        if trace is not None:
            trace.finish_turn(
                turn_id,
                transcript=turn.transcript,
                heard=bool(turn.transcript) or not announce,
                sentences=spoken_sentences,
                reply_text=turn.spoken_text,
                reply_pcm=bytes(sent_pcm),
                ws_frames=ws_frames,
                timings=turn.timings.as_dict(),
                error="WebSocket disconnected mid-reply",
            )
        raise
    except Exception as exc:
        log.exception("streamed turn failed")
        if trace is not None:
            trace.finish_turn(
                turn_id,
                transcript=turn.transcript,
                heard=bool(turn.transcript) or not announce,
                sentences=spoken_sentences,
                reply_text=turn.spoken_text,
                reply_pcm=bytes(sent_pcm),
                ws_frames=ws_frames,
                timings=turn.timings.as_dict(),
                error=f"{type(exc).__name__}: {exc}",
            )
        try:
            await websocket.send_json({"type": "error", "message": "speech engine unavailable"})
        except (WebSocketDisconnect, RuntimeError):
            pass  # the doll is already gone: nothing to tell it
        return True  # an engine failure is not the child's silence
    finally:
        await run_in_threadpool(sentences.close)  # frees the model even if the doll vanished
