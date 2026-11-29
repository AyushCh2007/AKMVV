"""Local audio validation and the optional Speaches client."""
import asyncio
from array import array
from fractions import Fraction
from io import BytesIO
import os

import av
import httpx
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.core.business_errors import BusinessError
from app.core.health import LocalModels, speech_model
from app.schemas.voice import Language, Transcribed, VoiceConfig
from app.voice.quality import UNUSABLE, usable_transcript

FORMATS = {
    "audio/webm": ("webm", "webm"),
    "audio/ogg": ("ogg", "ogg"),
    "audio/mp4": ("mp4", "m4a"),
    "audio/wav": ("wav", "wav"),
    "audio/x-wav": ("wav", "wav"),
}
SLOT = asyncio.Semaphore(1)
UNAVAILABLE = "Voice entry is unavailable. Use manual entry or try again when the configured speech model is ready."


def threshold(name: str, default: float, low: float, high: float) -> float:
    raw = float(os.getenv(f"VOICE_{name}", str(default)))
    return max(low, min(high, raw))


def limits(available: bool = False) -> VoiceConfig:
    return VoiceConfig(
        available=available,
        model=speech_model(),
        max_seconds=max(1, min(30, int(os.getenv("VOICE_MAX_SECONDS", "30")))),
        max_bytes=max(1024, min(10_485_760, int(os.getenv("VOICE_MAX_BYTES", "10485760")))),
        min_seconds=threshold("MIN_SECONDS", 0.45, 0.2, 0.95),
        quiet_rms=threshold("QUIET_RMS", 0.006, 0.001, 0.1),
        speech_rms=threshold("SPEECH_RMS", 0.015, 0.001, 0.2),
        clipping_ratio=threshold("CLIPPING_RATIO", 0.04, 0.001, 1),
        noise_ratio=threshold("NOISE_RATIO", 0.85, 0.2, 1),
    )


def validate_audio(data: bytes, mime: str, config: VoiceConfig) -> str:
    if not data:
        raise BusinessError("empty_audio", "Record something before continuing.", 422, "file")
    if len(data) > config.max_bytes:
        raise BusinessError("audio_too_large", "This recording exceeds the upload limit.", 413, "file")
    if mime not in FORMATS:
        raise BusinessError("unsupported_audio", "Use a WebM, Ogg, MP4 or WAV audio recording.", 415, "file")
    format_name, extension = FORMATS[mime]
    duration = Fraction()
    peak = 0
    try:
        with av.open(BytesIO(data), format=format_name) as container:
            if len(container.streams.audio) != 1 or len(container.streams) != 1:
                raise BusinessError("invalid_audio", "Upload one audio track.", 422, "file")
            resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
            for frame in container.decode(audio=0):
                duration += Fraction(frame.samples, frame.sample_rate)
                if duration > config.max_seconds + Fraction(1, 4):
                    raise BusinessError("audio_too_long", "This recording exceeds the time limit.", 422, "file")
                # Inspect near-silence in the same format Speaches decodes, and forward the untouched upload.
                if peak < 32:
                    for pcm in resampler.resample(frame):
                        samples = array("h")
                        samples.frombytes(bytes(pcm.planes[0])[:pcm.samples * samples.itemsize])
                        if samples:
                            peak = max(peak, max(samples), -min(samples))
    except (av.FFmpegError, EOFError, ValueError, ZeroDivisionError) as error:
        raise BusinessError("invalid_audio", "This recording could not be decoded.", 422, "file") from error
    if duration < Fraction(str(config.min_seconds)):
        raise BusinessError("poor_audio", "This recording is too short. Try again.", 422, "file")
    if peak < 32:
        raise BusinessError("poor_audio", "This recording is silent or too quiet. Try again.", 422, "file")
    return extension


def client() -> httpx.AsyncClient:
    base = os.getenv("SPEACHES_BASE_URL", "http://speaches:8000").rstrip("/")
    return httpx.AsyncClient(base_url=base, timeout=2.0, trust_env=False)


async def available(connection: httpx.AsyncClient, model_id: str) -> bool:
    try:
        result = await connection.get("/v1/models")
        result.raise_for_status()
        listed = LocalModels.model_validate_json(result.content)
    except (httpx.HTTPError, ValidationError):
        return False
    return any(model.id == model_id for model in listed.data)


async def configuration() -> VoiceConfig:
    config = limits()
    async with client() as connection:
        config.available = config.model is not None and await available(connection, config.model)
    return config


async def transcribe(data: bytes, mime: str, language: Language, config: VoiceConfig) -> Transcribed:
    if SLOT.locked():
        raise BusinessError("speech_busy", "Voice recognition is busy. Try again in a moment.", 503)
    async with SLOT:
        extension = await run_in_threadpool(validate_audio, data, mime, config)
        async with client() as connection:
            if config.model is None or not await available(connection, config.model):
                raise BusinessError("speech_unavailable", UNAVAILABLE, 503)
            fields = {"model": config.model, "response_format": "json", "temperature": "0", "vad_filter": "true"}
            if language != "auto":
                fields["language"] = language
            try:
                async with asyncio.timeout(90):
                    result = await connection.post(
                        "/v1/audio/transcriptions", data=fields,
                        files={"file": (f"recording.{extension}", data, mime)},
                        timeout=httpx.Timeout(85, connect=3),
                    )
                result.raise_for_status()
            except (httpx.TimeoutException, TimeoutError) as error:
                raise BusinessError("speech_timeout", "Voice recognition timed out. Try again or enter manually.", 504) from error
            except httpx.HTTPError as error:
                raise BusinessError("speech_unavailable", UNAVAILABLE, 503) from error
        try:
            payload = result.json()
            text = payload.get("text") if isinstance(payload, dict) else None
        except ValueError as error:
            raise BusinessError("speech_invalid_response", "Voice recognition returned an unreadable response.", 502) from error
        if not isinstance(text, str):
            raise BusinessError("speech_invalid_response", "Voice recognition returned an unreadable response.", 502)
        if not usable_transcript(text):
            raise BusinessError("poor_audio", UNUSABLE, 422, "file")
        return Transcribed(text=text, language=language)
