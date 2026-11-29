"""One-model-at-a-time, local-only benchmark for the pinned Speaches image."""
import argparse
import base64
from datetime import UTC, datetime
import json
from pathlib import Path
import subprocess
import sys
import time

IMAGE = "ghcr.io/speaches-ai/speaches@sha256:21e3df06d842fb7802ab470dd77c25f0e8c0d22950e8d8c6ae886e851af53ef8"
CACHE = "akmvv_phase42_model_cache"
RUNTIME = "akmvv_phase42_bench"
RESULTS = Path(__file__).resolve().parents[1] / "frontend" / "test-results" / "phase42"
MODELS = ("Systran/faster-whisper-small", "Systran/faster-whisper-medium")
CASE_FILES = {"english": "english.wav", "hindi": "hindi.wav", "hinglish": "sale.wav"}
CASES = {
    "english": {
        "prompt": "Sold two kilograms of rice to Ramesh for 120 rupees on credit.",
        "modes": ["en", "auto"], "processing": True, "amount": "120.00",
        "items": [{"product": "Rice", "quantity": "2.000", "unit": "kg", "unit_price": "60.00"}],
    },
    "hindi": {
        "prompt": "रमेश को दो किलो चावल और एक किलो चीनी उधार दिया, कुल एक सौ अस्सी रुपये।",
        "modes": ["hi"], "processing": True, "amount": "180.00",
        "items": [
            {"product": "Rice", "quantity": "2.000", "unit": "kg", "unit_price": "60.00"},
            {"product": "Sugar", "quantity": "1.000", "unit": "kg", "unit_price": "60.00"},
        ],
    },
    "hinglish": {
        "prompt": "Ramesh ko 2 kilo chawal aur 1 kilo chini diya, total 180 rupaye udhaar mein.",
        "modes": ["auto"], "processing": True, "amount": "180.00",
        "items": [
            {"product": "Rice", "quantity": "2.000", "unit": "kg", "unit_price": "60.00"},
            {"product": "Sugar", "quantity": "1.000", "unit": "kg", "unit_price": "60.00"},
        ],
    },
}
CASES["english_raw"] = CASES["english"] | {"processing": False}

# This program runs inside the isolated image, where only localhost is reachable.
RUNNER = r"""
import base64, hashlib, io, json, sys, time
from pathlib import Path

import av
import httpx
from huggingface_hub import snapshot_download

model = sys.argv[1]
cases = json.load(sys.stdin)
cache = Path(snapshot_download(model, local_files_only=True))
peak_file = Path("/sys/fs/cgroup/memory.peak")
if not peak_file.is_file():
    raise SystemExit("This benchmark requires a cgroup v2 memory.peak counter.")

def peak():
    return int(peak_file.read_text())

with httpx.Client(base_url="http://127.0.0.1:8000", timeout=90, trust_env=False) as client:
    for _ in range(60):
        try:
            if client.get("/health", timeout=1).is_success:
                break
        except httpx.TransportError:
            pass
        time.sleep(0.5)
    else:
        raise SystemExit("Speaches did not become ready.")
    if client.get("/api/ps").raise_for_status().json()["models"]:
        raise SystemExit("The benchmark server already has a model loaded.")

    inputs = []
    for case in cases:
        audio = base64.b64decode(case["data"], validate=True)
        with av.open(io.BytesIO(audio)) as container:
            tracks = container.streams.audio
            if len(tracks) != 1:
                raise SystemExit("Expected one audio track.")
            codec = tracks[0].codec_context
            samples = sum(frame.samples for frame in container.decode(audio=0))
            duration = samples / codec.sample_rate
            if not 0.45 <= duration <= 30.25:
                raise SystemExit("Recordings must last between 0.45 and 30 seconds.")
            meta = dict(sha256=hashlib.sha256(audio).hexdigest(), bytes=len(audio), codec=codec.name,
                        sample_rate=codec.sample_rate, channels=codec.channels,
                        duration_seconds=round(duration, 3))
        inputs.append((case, audio, meta))

    started = time.perf_counter()
    client.post("/api/ps/" + model).raise_for_status()
    loaded = time.perf_counter()
    if client.get("/api/ps").raise_for_status().json()["models"] != [model]:
        raise SystemExit("The isolated server did not load exactly the requested model.")
    rows = []

    def transcribe(case, audio, meta, mode, phase):
        fields = dict(model=model, response_format="verbose_json", temperature="0", vad_filter="true")
        if mode != "auto":
            fields["language"] = mode
        begin = time.perf_counter()
        reply = client.post("/v1/audio/transcriptions", data=fields,
                            files={"file": ("sample", audio, case["mime"])})
        end = time.perf_counter()
        result = reply.raise_for_status().json()
        text = result["text"].strip()
        rows.append(dict(case=case["case"], mode=mode, phase=phase,
                         inference_seconds=round(end - begin, 3), detected_language=result.get("language"),
                         text=text[:2000], text_length=len(text), audio=meta))
        return end

    case, audio, meta = inputs[0]
    cold_done = transcribe(case, audio, meta, case["modes"][0], "first_after_load")
    for case, audio, meta in inputs:
        for mode in case["modes"]:
            transcribe(case, audio, meta, mode, "warm")

print(json.dumps(dict(
    model=model, revision=cache.name, cached_payload_bytes=sum(f.stat().st_size for f in cache.iterdir() if f.is_file()),
    load_seconds=round(loaded - started, 3), cold_end_to_end_seconds=round(cold_done - started, 3),
    peak_memory_bytes=peak(), results=rows
), ensure_ascii=False))
"""


def docker(*args: str, payload: bytes | None = None, timeout: float = 60) -> bytes:
    return subprocess.run(["docker", *args], input=payload, stdout=subprocess.PIPE, check=True, timeout=timeout).stdout


def run_model(model: str, inputs: bytes, deadline: float) -> dict:
    print(f"Starting isolated {model} benchmark", file=sys.stderr, flush=True)
    docker(
        "run", "--rm", "-d", "--pull=never", "--name", RUNTIME, "--network", "none", "--memory=5g", "--memory-swap=5g", "--cpus=6",
        "-e", "HF_HUB_OFFLINE=1", "-e", "WHISPER__INFERENCE_DEVICE=cpu", "-e", "WHISPER__COMPUTE_TYPE=int8",
        "-e", "WHISPER__CPU_THREADS=6", "-e", "WHISPER__NUM_WORKERS=1", "-e", "WHISPER__TTL=-1",
        "--mount", f"type=volume,source={CACHE},target=/home/ubuntu/.cache/huggingface/hub,readonly", IMAGE,
    )
    try:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Benchmark deadline reached.")
        result = docker("exec", "-i", "-e", "PYTHONIOENCODING=utf-8", RUNTIME,
                        "python", "-c", RUNNER, model, payload=inputs, timeout=remaining)
        report = json.loads(result)
        print(f"Finished {model}: cold {report['cold_end_to_end_seconds']:.2f}s, "
              f"peak {report['peak_memory_bytes'] / (1024 ** 3):.2f} GiB", file=sys.stderr, flush=True)
        return report
    finally:
        # The container (and context/model memory) is disposable. The named cache is retained.
        subprocess.run(["docker", "stop", "-t", "2", RUNTIME], stdout=subprocess.DEVNULL, timeout=15, check=False)


def validate_inputs(samples: list[dict]) -> list[dict]:
    if not samples or len(samples) > len(CASES):
        raise ValueError("Supply between one and four independent clips.")
    seen = set()
    result = []
    for sample in samples:
        case = sample["case"]
        if case not in CASES or case in seen:
            raise ValueError("Unknown or duplicate sample case.")
        if sample["mime"] not in {"audio/webm", "audio/ogg", "audio/mp4", "audio/wav"}:
            raise ValueError("Expected WebM, Ogg, MP4 or WAV.")
        data = base64.b64decode(sample["data"], validate=True)
        if not 0 < len(data) <= 10 * 1024 * 1024:
            raise ValueError("Expected a nonempty clip with at most 10 MiB.")
        seen.add(case)
        result.append(sample | {"modes": CASES[case]["modes"]})
    return result


def save_report(report: dict) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    destination = RESULTS / f"benchmark-{now:%Y%m%dT%H%M%S%fZ}.json"
    with destination.open("x", encoding="utf-8", newline="\n") as file:
        json.dump({"created_at": now.isoformat(), **report}, file, ensure_ascii=False, indent=2)
        file.write("\n")
    return destination


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("--cases", action="store_true", help="List recording instructions without running a benchmark")
    source.add_argument("--stdin", action="store_true", help="Read the in-memory recordings from the browser diagnostic")
    source.add_argument("--fixtures", type=Path, help="Run the existing synthetic WAV files for a smoke check")
    cli.add_argument("--minutes", type=int, default=40)
    cli.add_argument("--stdout", action="store_true", help="Also print the report as ASCII-safe JSON")
    args = cli.parse_args()
    if args.cases:
        print(json.dumps(CASES, ensure_ascii=False))
        return
    if not 1 <= args.minutes <= 45:
        cli.error("Inference and scoring must fit within 1–45 minutes.")
    docker("volume", "inspect", CACHE)
    if args.fixtures:
        recordings = [{"case": case, "mime": "audio/wav", "data": base64.b64encode(
            (args.fixtures / name).read_bytes()).decode()} for case, name in CASE_FILES.items()]
    else:
        recordings = json.load(sys.stdin)
        if {sample["case"] for sample in recordings} != set(CASES):
            cli.error("Record all four physical microphone cases.")
        for sample in recordings:
            track = sample.get("track", {})
            settings = [track.get(key) for key in ("noiseSuppression", "echoCancellation", "autoGainControl")]
            if sample["case"] == "english_raw" and settings != [False, False, False]:
                cli.error(f"The browser did not verify all three processing options were off: {settings}.")
    inputs = validate_inputs(recordings)
    capture = [{"case": sample["case"], "mime": sample["mime"], "track": sample.get("track")} for sample in inputs]
    deadline = time.monotonic() + args.minutes * 60
    payload = json.dumps(inputs).encode()
    models = [run_model(model, payload, deadline) for model in MODELS]
    signatures = [[(run["case"], run["mode"], run["phase"], run["audio"]["sha256"])
                   for run in model["results"]] for model in models]
    if signatures[0] != signatures[1]:
        raise RuntimeError("The models did not receive the same clips and modes.")
    scorer = Path(__file__).with_name("score_voice_benchmark.py").read_text(encoding="utf-8")
    scores = docker("run", "--rm", "-i", "--pull=never", "--network", "none", "--entrypoint", "python",
                    "akmvv_phase4_mic-backend", "-c", scorer,
                    payload=json.dumps({"models": models, "cases": CASES}).encode(), timeout=60)
    report = {"source": "synthetic fixture" if args.fixtures else "physical microphone",
              "identical_audio_verified": True,
              "configuration": "CPU int8, six threads, one worker, prompt-free, temperature 0, VAD on",
              "capture": capture, "models": json.loads(scores)}
    destination = save_report(report)
    print(f"UTF-8 benchmark report: {destination}", file=sys.stderr if args.stdout else sys.stdout)
    if args.stdout:
        print(json.dumps(report, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
