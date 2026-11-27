"""HTTP API for the parent app: progress, alerts, settings, sessions, questions.

A thin layer over parent/service.py. Own token (PARENT_TOKEN), different from the doll's, so a doll
that is stolen or hacked cannot read the child's progress or change the settings.
Interactive documentation for the app developer: GET /docs.
"""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel

from ..config import Settings
from ..parent.service import ParentService, ValidationError


class SettingsUpdate(BaseModel):
    """Only the fields that are sent are changed. daily_limit_minutes: null removes the limit."""

    subjects: list[str] | None = None
    weights: dict[str, float] | None = None
    daily_limit_minutes: int | None = None


class NewQuestion(BaseModel):
    subject: str
    level: int
    kind: str
    text: str
    answers: list[str]
    hint: str
    explanation: str


def build_parent_router(service: ParentService, settings: Settings) -> APIRouter:
    def require_parent(authorization: str | None = Header(default=None)) -> None:
        expected = f"Bearer {settings.parent_token}"
        if not authorization or not secrets.compare_digest(authorization, expected):
            raise HTTPException(status_code=401, detail="invalid or missing parent token")

    router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_parent)], tags=["parent app"])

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

    return router
