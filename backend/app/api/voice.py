from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, File, Form, Request, Response, UploadFile

from app.api.business import DraftSession, SESSION_COOKIE, SameOrigin, WriteSession, read_session_cookie
from app.schemas.business import DraftRead
from app.schemas.voice import Corrected, Correction, Language, ParseRequest, Transcribed, VoiceConfig
from app.services import voice
from app.voice import speaches

router = APIRouter(tags=["voice"])


@router.get("/voice/config")
async def voice_configuration() -> VoiceConfig:
    return await speaches.configuration()


@router.post("/voice/transcribe", dependencies=SameOrigin)
async def voice_transcribe(
    file: Annotated[UploadFile, File()], language: Annotated[Language, Form()] = "auto",
) -> Transcribed:
    config = speaches.limits()
    try:
        audio = await file.read(config.max_bytes + 1)
        mime = (file.content_type or "").split(";", 1)[0].strip().lower()
        return await speaches.transcribe(audio, mime, language, config)
    finally:
        await file.close()


@router.post("/voice/parse", status_code=201, dependencies=SameOrigin)
def voice_parse(data: ParseRequest, request: Request, response: Response, session: WriteSession) -> DraftRead:
    previous = read_session_cookie(request)
    session_id = previous or uuid4()
    draft = voice.parse_draft(session, session_id, data.transcript)
    if previous is None:
        response.set_cookie(
            SESSION_COOKIE, str(session_id), httponly=True, samesite="strict",
            secure=request.url.scheme == "https", path="/api/v1",
        )
    return draft


@router.post("/drafts/{draft_id}/correct", dependencies=SameOrigin)
def voice_correct(draft_id: UUID, data: Correction, session_id: DraftSession, session: WriteSession) -> Corrected:
    return voice.correct_draft(session, draft_id, session_id, data)
