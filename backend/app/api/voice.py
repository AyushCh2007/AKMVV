from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, File, Form, Request, Response, UploadFile

from app.api.business import DraftSession, SESSION_COOKIE, SameOrigin, WriteSession, read_session_cookie
from app.api.catalog import ReadSession
from app.schemas.business import DraftRead
from app.schemas.voice import (
    CandidateSelection, Corrected, Correction, Language, ParseRequest, RepaymentContext, Transcribed,
    VoiceConfig, VoiceQuery, VoiceQueryResult,
)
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


@router.get("/voice/repayment-context/{draft_id}")
def voice_repayment_context(draft_id: UUID, session_id: DraftSession, session: ReadSession) -> RepaymentContext:
    customer, expires_at = voice.repayment_source(session, session_id, draft_id)
    return RepaymentContext(source_draft_id=draft_id, customer_name=customer.name, expires_at=expires_at)


@router.post("/voice/parse", status_code=201, dependencies=SameOrigin)
def voice_parse(data: ParseRequest, request: Request, response: Response, session: WriteSession) -> DraftRead:
    previous = read_session_cookie(request)
    session_id = previous or uuid4()
    draft = voice.parse_draft(session, session_id, data.transcript, data.source_draft_id)
    if previous is None:
        response.set_cookie(
            SESSION_COOKIE, str(session_id), httponly=True, samesite="strict",
            secure=request.url.scheme == "https", path="/api/v1",
        )
    return draft


@router.post("/voice/query", dependencies=SameOrigin)
def voice_query(data: VoiceQuery, session: ReadSession) -> VoiceQueryResult:
    return voice.answer_query(session, data)


@router.post("/drafts/{draft_id}/correct", dependencies=SameOrigin)
def voice_correct(
    draft_id: UUID, data: Correction | CandidateSelection, session_id: DraftSession, session: WriteSession,
) -> Corrected:
    return voice.correct_draft(session, draft_id, session_id, data)
