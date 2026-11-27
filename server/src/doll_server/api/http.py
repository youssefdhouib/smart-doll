"""Phase 1: POST /talk receives a WAV, returns the spoken reply as a WAV.

Thin layer: checks the token, decodes the audio, calls the core, encodes the answer.
"""

from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from ..config import Settings
from ..core.audio import (
    SAMPLE_RATE,
    AudioError,
    duration_s,
    pcm16_to_wav,
    resample_pcm16,
    wav_to_pcm16,
)
from ..core.conversation import Conversation

log = logging.getLogger("doll_server.http")

MAX_BODY_BYTES = 8 * 1024 * 1024
MIN_AUDIO_S = 0.2


def build_router(conversation: Conversation, settings: Settings) -> APIRouter:
    router = APIRouter()
    one_turn_at_a_time = threading.Lock()  # one doll, one model: never run two turns at once

    def check_token(authorization: str | None) -> None:
        expected = f"Bearer {settings.doll_token}"
        if not authorization or not secrets.compare_digest(authorization, expected):
            raise HTTPException(status_code=401, detail="invalid or missing token")

    def run_turn(wav: bytes) -> tuple[bytes, dict[str, float]]:
        try:
            pcm, rate = wav_to_pcm16(wav)
        except AudioError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        seconds = duration_s(pcm, rate)
        if seconds < MIN_AUDIO_S:
            raise HTTPException(status_code=400, detail="audio too short")
        if seconds > settings.max_audio_seconds:
            raise HTTPException(status_code=413, detail="audio too long")

        pcm = resample_pcm16(pcm, rate, SAMPLE_RATE)
        with one_turn_at_a_time:
            try:
                result = conversation.respond(pcm, SAMPLE_RATE)
            except Exception:
                log.exception("conversation turn failed")
                raise HTTPException(status_code=503, detail="speech engine unavailable") from None

        timings = result.timings.as_dict()
        _append_log(settings.logs_dir / "turns.jsonl", {"audio_s": round(seconds, 2), **timings})
        return pcm16_to_wav(result.audio, result.sample_rate), timings

    @router.get("/health")
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "profile": settings.model_profile,
            "stt": str(settings.stt_model),
            "llm": str(settings.llm_model),
            "tts": str(settings.tts_voice),
        }

    @router.post("/talk")
    async def talk(request: Request, authorization: str | None = Header(default=None)) -> Response:
        check_token(authorization)
        body = await request.body()
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="request too large")
        wav, timings = await run_in_threadpool(run_turn, body)
        return Response(content=wav, media_type="audio/wav", headers={"X-Timings": json.dumps(timings)})

    return router


def _append_log(path: Path, record: dict[str, float]) -> None:
    """One JSON line per turn: timings only, never what the child said (privacy)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": round(time.time(), 3), **record}) + "\n")
    except OSError:
        log.warning("could not write turn log", exc_info=True)
