from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.core.health import database_available, speech_available

router = APIRouter(prefix="/health", tags=["health"])


class Healthy(BaseModel):
    status: Literal["ok"] = "ok"


class HealthError(BaseModel):
    code: str
    message: str
    request_id: str


class Unavailable(BaseModel):
    error: HealthError


UNAVAILABLE_RESPONSE = {503: {"model": Unavailable}}


def unavailable(code: str, message: str) -> JSONResponse:
    payload = Unavailable(error=HealthError(code=code, message=message, request_id=str(uuid4())))
    return JSONResponse(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content=payload.model_dump())


@router.get("/live")
def live() -> Healthy:
    return Healthy()


@router.get("/ready", response_model=Healthy, responses=UNAVAILABLE_RESPONSE)
def ready() -> Healthy | JSONResponse:
    if database_available():
        return Healthy()
    return unavailable("database_unavailable", "The database is unavailable.")


@router.get("/speech", response_model=Healthy, responses=UNAVAILABLE_RESPONSE)
def speech() -> Healthy | JSONResponse:
    if speech_available():
        return Healthy()
    return unavailable("speech_unavailable", "Speech is unavailable.")
