"""HTTP API for the parent app: progress, results, alerts, settings, profile, questions, Try the doll.

A thin layer over parent/service.py. Own token (PARENT_TOKEN), different from the doll's, so a doll
that is stolen or hacked cannot read the child's progress or change the settings.
Interactive documentation for the app developer: GET /docs.
"""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel

from ..config import Settings
from ..debug_trace import DebugTrace
from ..parent.pairing import Pairing
from ..parent.service import ParentService, ValidationError


class SettingsUpdate(BaseModel):
    """Only the fields that are sent are changed. daily_limit_minutes: null removes the limit."""

    subjects: list[str] | None = None
    weights: dict[str, float] | None = None
    daily_limit_minutes: int | None = None


class PairRequest(BaseModel):
    code: str
    name: str = "phone"


class ProfileUpdate(BaseModel):
    """Only the fields that are sent are changed. age: null = not set."""

    name: str | None = None
    say: str | None = None
    age: int | None = None


class QuestionEdit(BaseModel):
    """Only the fields that are sent are changed."""

    subject: str | None = None
    level: int | None = None
    kind: str | None = None
    text: str | None = None
    answers: list[str] | None = None
    hint: str | None = None
    explanation: str | None = None


class Switch(BaseModel):
    enabled: bool


class Talked(BaseModel):
    done: bool = True


class Said(BaseModel):
    text: str


class NewQuestion(BaseModel):
    subject: str
    level: int
    kind: str
    text: str
    answers: list[str]
    hint: str
    explanation: str


def build_parent_router(
    service: ParentService,
    settings: Settings,
    pairing: Pairing | None = None,
    trace: DebugTrace | None = None,
) -> APIRouter:
    def require_parent(authorization: str | None = Header(default=None)) -> None:
        """The server's own PARENT_TOKEN, or the token a phone got by pairing."""
        if authorization and secrets.compare_digest(authorization, f"Bearer {settings.parent_token}"):
            return
        if authorization and authorization.startswith("Bearer ") and pairing is not None and pairing.is_valid(authorization[7:]):
            return
        raise HTTPException(status_code=401, detail="invalid or missing parent token")

    router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_parent)], tags=["parent app"])
    open_router = APIRouter(prefix="/api/v1", tags=["pairing"])
    if pairing is not None:

        @open_router.post("/pair")
        def pair(body: PairRequest) -> dict:
            """Trade the 6-digit code for this phone's own token. No token needed: the code is the proof."""
            result = pairing.redeem(body.code, body.name)
            if result is None:
                raise HTTPException(status_code=401, detail="wrong or expired code")
            return {"device_id": result[0], "token": result[1]}

        @router.post("/pair/code")
        def pair_code() -> dict:
            """A new 6-digit code (valid 10 minutes, works once) to pair another phone."""
            return {"code": pairing.new_code(), "expires_in_s": 600}

        @router.get("/devices")
        def devices() -> list[dict]:
            return pairing.devices()

        @router.delete("/devices/{device_id}", status_code=204)
        def remove_device(device_id: int) -> None:
            if not pairing.revoke(device_id):
                raise HTTPException(status_code=404, detail="no such device")


    def refused(error: ValidationError) -> HTTPException:
        return HTTPException(status_code=422, detail={"problems": error.problems})

    @router.get("/overview")
    def overview() -> dict:
        """First screen: today's time and limit, each subject's level, and the latest worrying alert."""
        return service.overview()

    @router.get("/progress")
    def progress(days: int = Query(14, ge=1, le=90)) -> dict:
        return service.progress(days)

    @router.get("/sessions")
    def sessions(days: int = Query(7, ge=1, le=90)) -> list[dict]:
        return service.sessions(days)

    @router.get("/alerts")
    def alerts(limit: int = Query(50, ge=1, le=500)) -> list[dict]:
        return service.alerts(limit)

    @router.get("/alerts/{alert_id}/audio")
    def alert_audio(alert_id: int) -> Response:
        """The child's voice for this alert (WAV). Only for a paired phone; never cached by the phone's browser."""
        wav = service.alert_audio(alert_id)
        if wav is None:
            raise HTTPException(status_code=404, detail="no recording for this alert")
        return Response(content=wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})

    @router.delete("/alerts/{alert_id}", status_code=204)
    def delete_alert(alert_id: int) -> None:
        if not service.delete_alert(alert_id):
            raise HTTPException(status_code=404, detail="no such alert")

    @router.delete("/alerts")
    def delete_alerts() -> dict:
        return {"deleted": service.delete_alerts()}

    @router.put("/alerts/{alert_id}/talked-about")
    def talked_about(alert_id: int, body: Talked) -> dict:
        """The parent talked with the child about it (done=false takes it back)."""
        if not service.mark_talked_about(alert_id, body.done):
            raise HTTPException(status_code=404, detail="no such alert")
        return {"id": alert_id, "talked_about": body.done}

    @router.get("/results")
    def results(subject: str | None = None) -> dict:
        """Each question finished: right first time / with a hint / not yet, the right answer; and what needs practice."""
        try:
            return service.results(subject)
        except ValidationError as error:
            raise refused(error) from error

    @router.get("/timeline")
    def timeline(limit: int = Query(30, ge=1, le=200)) -> list[dict]:
        """The last wake-ups, newest first."""
        return service.timeline(limit)

    @router.get("/weekly")
    def weekly() -> dict:
        """The last 7 days against the 7 before."""
        return service.weekly()

    @router.get("/phrases")
    def phrases() -> list[dict]:
        """What the doll says: its fixed sentences, grouped."""
        return service.phrases()

    @router.get("/profile")
    def get_profile() -> dict:
        return service.profile()

    @router.put("/profile")
    def put_profile(body: ProfileUpdate) -> dict:
        try:
            return service.update_profile(body.model_dump(exclude_unset=True))
        except ValidationError as error:
            raise refused(error) from error

    @router.post("/speak")
    def speak(body: Said) -> Response:
        """The doll's voice saying a short text (WAV): to hear how it says the name, or a Try the doll answer."""
        try:
            wav = service.speak(body.text)
        except ValidationError as error:
            raise refused(error) from error
        except LookupError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        return Response(content=wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})

    @router.post("/try/start")
    def try_start() -> dict:
        """Try the doll: a new pretend conversation (nothing is saved, no alert is sent)."""
        try:
            return service.try_start()
        except LookupError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error

    @router.post("/try/say")
    def try_say(body: Said) -> dict:
        """Try the doll: what the doll answers to a sentence the child could say."""
        try:
            return service.try_say(body.text)
        except ValidationError as error:
            raise refused(error) from error
        except LookupError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error

    @router.post("/subjects/{subject}/reset-level")
    def reset_level(subject: str) -> dict:
        """Start the subject again at the level for the child's age (answers already given stay)."""
        try:
            return service.reset_level(subject)
        except ValidationError as error:
            raise refused(error) from error

    @router.get("/settings")
    def get_settings() -> dict:
        return service.settings()

    @router.put("/settings")
    def put_settings(body: SettingsUpdate) -> dict:
        try:
            return service.update_settings(body.model_dump(exclude_unset=True))
        except ValidationError as error:
            raise refused(error) from error

    @router.get("/questions")
    def questions(subject: str | None = None) -> list[dict]:
        return service.questions(subject)

    @router.post("/questions", status_code=201)
    def add_question(body: NewQuestion) -> dict:
        try:
            return service.add_question(body.model_dump())
        except ValidationError as error:
            raise refused(error) from error

    @router.put("/questions/{question_id}")
    def edit_question(question_id: int, body: QuestionEdit) -> dict:
        try:
            question = service.edit_question(question_id, body.model_dump(exclude_unset=True, exclude_none=True))
        except ValidationError as error:
            raise refused(error) from error
        if question is None:
            raise HTTPException(status_code=404, detail="no such question")
        return question

    @router.put("/questions/{question_id}/enabled")
    def switch_question(question_id: int, body: Switch) -> dict:
        """Turn a question off (the doll stops asking it) or back on."""
        question = service.set_question_enabled(question_id, body.enabled)
        if question is None:
            raise HTTPException(status_code=404, detail="no such question")
        return question

    @router.delete("/questions/{question_id}")
    def delete_question(question_id: int) -> dict:
        """Your own question never asked is deleted; a starter question, or one with results, is turned off."""
        outcome = service.delete_question(question_id)
        if outcome == "missing":
            raise HTTPException(status_code=404, detail="no such question")
        return {"id": question_id, "result": outcome}

    if trace is not None:

        @router.get("/debug/trace")
        def debug_trace() -> dict:
            """In-memory live audio & AI pipeline trace (volatile RAM only, never saved to SQLite)."""
            return {
                "doll": service.overview()["doll"],
                **trace.snapshot(),
            }

        @router.get("/debug/audio/{turn_id}/{kind}")
        def debug_audio(turn_id: int, kind: str) -> Response:
            if kind not in ("input", "reply"):
                raise HTTPException(status_code=400, detail="kind must be input or reply")
            wav = trace.get_audio(turn_id, kind)
            if wav is None:
                raise HTTPException(status_code=404, detail="audio snapshot expired or unavailable")
            return Response(content=wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})

        @router.post("/debug/beep")
        async def debug_beep() -> dict:
            sender = trace.get_beep_sender()
            if sender is None:
                raise HTTPException(status_code=409, detail="Doll is not connected on WebSocket")
            try:
                return await sender()
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"Failed to send test beep: {exc}") from exc

        @router.post("/debug/gain")
        async def debug_gain(percent: int = Query(..., ge=5, le=100)) -> dict:
            sender = trace.get_gain_sender()
            if sender is None:
                raise HTTPException(status_code=409, detail="Doll is not connected on WebSocket")
            try:
                return await sender(percent)
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"Failed to update gain: {exc}") from exc

        @router.post("/debug/clear", status_code=204)
        def debug_clear() -> None:
            trace.clear()

    top = APIRouter()
    top.include_router(open_router)  # /pair is open: the code is the proof
    top.include_router(router)
    return top
