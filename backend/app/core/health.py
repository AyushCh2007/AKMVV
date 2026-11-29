import os

import httpx
from pydantic import BaseModel, ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import engine

WHISPER_SMALL = "Systran/faster-whisper-small"
WHISPER_MEDIUM = "Systran/faster-whisper-medium"


def speech_model() -> str | None:
    model = os.getenv("SPEACHES_MODEL", WHISPER_MEDIUM)
    return model if model in {WHISPER_MEDIUM, WHISPER_SMALL} else None


class LocalModel(BaseModel):
    id: str


class LocalModels(BaseModel):
    data: list[LocalModel]


def database_available() -> bool:
    try:
        with engine.connect() as connection:
            connection.execute(text("SET LOCAL statement_timeout = '2s'"))
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return False
    return True


def speech_available() -> bool:
    model_id = speech_model()
    if model_id is None:
        return False
    base_url = os.getenv("SPEACHES_BASE_URL", "http://speaches:8000").rstrip("/")
    try:
        response = httpx.get(f"{base_url}/v1/models", timeout=2.0, trust_env=False)
        response.raise_for_status()
        models = LocalModels.model_validate_json(response.content)
    except (httpx.HTTPError, ValidationError):
        return False
    return any(model.id == model_id for model in models.data)
