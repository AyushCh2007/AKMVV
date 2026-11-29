"""Compare a local audio file through AKMVV and its private Speaches service."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.error
import urllib.request
from uuid import uuid4

MEDIA_TYPES = {
    ".wav": "audio/wav", ".webm": "audio/webm", ".ogg": "audio/ogg",
    ".opus": "audio/ogg", ".m4a": "audio/mp4", ".mp4": "audio/mp4",
}
MAX_BYTES = 10 * 1024 * 1024

# Runs in the existing Speaches container. stdin is the unmodified recording.
DIRECT = r"""
import hashlib, io, json, sys, time
import av, httpx
from faster_whisper.audio import decode_audio

mime, filename, language, experiments, model = sys.argv[1:]
audio = sys.stdin.buffer.read()
with av.open(io.BytesIO(audio)) as container:
    stream = container.streams.audio[0]
    codec = stream.codec_context
    samples = sum(frame.samples for frame in container.decode(audio=0))
    print(json.dumps({"bytes": len(audio), "sha256": hashlib.sha256(audio).hexdigest(),
        "container": container.format.name, "codec": codec.name, "sample_rate": codec.sample_rate,
        "channels": codec.channels, "duration_seconds": round(samples / codec.sample_rate, 3),
        "asr_samples_at_16khz_mono": len(decode_audio(io.BytesIO(audio)))}), flush=True)
fields = {"model": model, "response_format": "verbose_json", "temperature": "0", "vad_filter": "true"}
if language != "auto":
    fields["language"] = language
variants = [("baseline", {})]
if experiments == "yes":
    prompt = "किराना दुकान में सामान की बिक्री, खरीद, उधार और भुगतान।" if language == "hi" else (
        "Kirana shop transaction. Sale, purchase, credit, repayment, rupees." if language == "en" else
        "Kirana shop transaction in Hindi or English. किराना दुकान में बिक्री और भुगतान।"
    )
    variants.extend([("VAD off", {"vad_filter": "false"}), ("temperature 0.2", {"temperature": "0.2"}),
                     ("domain prompt", {"prompt": prompt})])
with httpx.Client(base_url="http://127.0.0.1:8000", timeout=90, trust_env=False) as client:
    listed = client.get("/v1/models")
    listed.raise_for_status()
    if not any(model.get("id") == fields["model"] for model in listed.json()["data"]):
        sys.exit("The selected speech model must be installed in the isolated project.")
    for name, settings in variants:
        started = time.monotonic()
        response = client.post("/v1/audio/transcriptions", data=fields | settings,
            files={"file": (filename, audio, mime)})
        result = response.json()
        print(json.dumps({"variant": name, "status": response.status_code, "seconds": round(time.monotonic() - started, 2),
              "detected_language": result.get("language"), "text": result.get("text", "")[:250],
              "text_length": len(result.get("text", ""))}, ensure_ascii=False), flush=True)
"""


def through_app(port: int, data: bytes, mime: str, extension: str, language: str) -> tuple[int, dict]:
    boundary = f"akmvv-{uuid4().hex}"
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="language"\r\n\r\n{language}\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="sample{extension}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/v1/voice/transcribe", data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    try:
        response = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=100)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", help="Audio file path, or - to read the bytes from stdin")
    parser.add_argument("--mime", choices=sorted(set(MEDIA_TYPES.values())), help="Required for stdin")
    parser.add_argument("--project", default="akmvv_phase4_mic")
    parser.add_argument("--port", type=int, default=8085)
    parser.add_argument("--language", choices=("auto", "en", "hi"), default="auto")
    parser.add_argument("--model", choices=("Systran/faster-whisper-medium", "Systran/faster-whisper-small"),
                        help="Defaults to the model reported by the isolated AKMVV instance.")
    parser.add_argument("--experiment", action="store_true")
    parser.add_argument("--direct-only", action="store_true", help="Omit the AKMVV replay when its response was already captured")
    args = parser.parse_args()
    if args.project == "akmvv" or args.port in {80, 443, 8080}:
        parser.error("Use an isolated verification project and port.")
    model = args.model
    if model is None:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            f"http://127.0.0.1:{args.port}/api/v1/voice/config", timeout=5
        ) as response:
            model = json.load(response).get("model")
        if model not in {"Systran/faster-whisper-medium", "Systran/faster-whisper-small"}:
            parser.error("AKMVV is not configured with a supported speech model.")
    if args.sample == "-":
        mime = args.mime
        if mime is None:
            parser.error("Set --mime when reading from stdin.")
        extension = next(ext for ext, media in MEDIA_TYPES.items() if media == mime)
        data = sys.stdin.buffer.read(MAX_BYTES + 1)
    else:
        sample = Path(args.sample)
        extension = sample.suffix.lower()
        mime = MEDIA_TYPES.get(extension)
        if not mime:
            parser.error("Use a WAV, WebM, Ogg/Opus or MP4/M4A sample.")
        with sample.open("rb") as file:
            data = file.read(MAX_BYTES + 1)
    if not 0 < len(data) <= MAX_BYTES:
        parser.error("Use a nonempty personal test sample of at most 10 MiB.")
    print(f"Sample sent to both paths: {len(data)} bytes, SHA-256 {hashlib.sha256(data).hexdigest()}", flush=True)
    subprocess.run(
        ["docker", "compose", "-p", args.project, "exec", "-T", "-e", "PYTHONIOENCODING=utf-8",
         "speaches", "python", "-c", DIRECT, mime, f"sample{extension}", args.language,
         "yes" if args.experiment else "no", model],
        input=data, check=True, env=os.environ | {"PYTHONIOENCODING": "utf-8"},
    )
    if args.direct_only:
        return
    status, result = through_app(args.port, data, mime, extension, args.language)
    if "text" in result:
        result["text_length"] = len(result["text"])
        result["text"] = result["text"][:250]
    print(json.dumps({"path": "AKMVV", "status": status, **result}, ensure_ascii=False))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
