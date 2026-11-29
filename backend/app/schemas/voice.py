from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from app.schemas.business import DraftRead, Input, Version

Language = Literal["auto", "en", "hi"]
Transcript = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
CorrectionField = Annotated[str, StringConstraints(
    pattern=r"^(customer_id|payment_method|amount|items\.[0-9]{1,2}\.(product_id|quantity|unit|unit_price))$",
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


class Correction(Input):
    field: CorrectionField
    transcript: Transcript
    version: Version


class Corrected(BaseModel):
    draft: DraftRead
    applied: bool
    message: str
