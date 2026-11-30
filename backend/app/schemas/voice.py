from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, StringConstraints

from app.schemas.business import DraftRead, Input, Unit, Version, VoiceCandidate, VoiceIssue

Language = Literal["auto", "en", "hi"]
Transcript = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
CorrectionField = Annotated[str, StringConstraints(
    pattern=r"^(customer_id|payment_method|amount|items\.(0|[1-9][0-9]?)\.(product_id|quantity|unit|unit_price))$",
)]


class VoiceConfig(BaseModel):
    available: bool
    model: str | None = None
    max_seconds: int
    max_bytes: int
    max_audio_retries: int = 2
    max_correction_attempts: int = 2
    min_seconds: float = 0.45
    quiet_rms: float = 0.006
    speech_rms: float = 0.015
    clipping_ratio: float = 0.04
    noise_ratio: float = 0.85


class Transcribed(BaseModel):
    text: Transcript
    language: Language


class ParseRequest(Input):
    transcript: Transcript
    source_draft_id: UUID | None = None


class RepaymentContext(BaseModel):
    source_draft_id: UUID
    customer_name: str
    expires_at: datetime


class VoiceQuery(Input):
    transcript: Transcript
    candidate_id: UUID | None = None


class StockAnswer(BaseModel):
    status: Literal["answered"] = "answered"
    kind: Literal["stock"] = "stock"
    entity: VoiceCandidate
    quantity: Decimal
    unit: Unit


class BalanceAnswer(BaseModel):
    status: Literal["answered"] = "answered"
    kind: Literal["balance"] = "balance"
    entity: VoiceCandidate
    balance: Decimal


class QueryClarification(BaseModel):
    status: Literal["clarification"] = "clarification"
    kind: Literal["stock", "balance"]
    issue: VoiceIssue


VoiceQueryResult = StockAnswer | BalanceAnswer | QueryClarification


class Correction(Input):
    field: CorrectionField
    transcript: Transcript
    version: Version


class CandidateSelection(Input):
    field: Annotated[str, StringConstraints(pattern=r"^(customer_id|items\.(0|[1-9][0-9]?)\.product_id)$")]
    candidate_id: UUID
    version: Version


class Corrected(BaseModel):
    draft: DraftRead
    applied: bool
    message: str
