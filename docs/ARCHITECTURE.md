# Architecture
React + TypeScript + Vite + Tailwind PWA → same-origin /api/v1 → FastAPI → SQLAlchemy/PostgreSQL. FastAPI also calls Speaches over internal HTTP using httpx. No external LLM. Browser MediaRecorder/Web Audio captures audio; browser speechSynthesis provides optional TTS. Rule-based Python parser (regex, multilingual lexicon, number normalization, exact aliases; RapidFuzz P1) and deterministic FSM.

## Services
| Service | Base/image | Exposure |
|---|---|---|
| frontend | node:24-alpine build, nginx:1.28-alpine static reverse proxy | 127.0.0.1:8080 by default |
| backend | python:3.12-slim | internal 8000 |
| db | postgres:16-alpine | internal 5432 |
| speaches | CPU image pinned to sha256:21e3df06d842fb7802ab470dd77c25f0e8c0d22950e8d8c6ae886e851af53ef8 | internal 8000 |
Use a named DB volume and an HF cache mounted at /home/ubuntu/.cache/huggingface/hub. Compose starts Speaches only when the speech profile or service is selected. Backend startup is independent of speech. After PostgreSQL is healthy, the backend runs Alembic and the transactional demo seed before serving. Catalog and audit reads use a repeatable-read snapshot across counts, page rows, and balance queries. Compose defaults use local fictional demo credentials. Nginx proxies /api on the application origin and serves the SPA fallback. The service worker excludes API requests from its cache. Remote Android microphones require HTTPS. Publish only the frontend port. Pin tested image versions or digests before release.

## Speech
MediaRecorder chooses a supported Opus container or MP4 and requests mono. Browser processing is the initial setting. The Raw microphone preference requests that noise suppression, echo cancellation and automatic gain control all be disabled. The browser and device may choose different channels and sample rates, so comparisons should record actual track settings. Web Audio still reports RMS, peaks, clipping and steady noise indicators in both modes. Thresholds have limits on identifying noise, intended speech and interruptions. Recorder cancellation or unmount stops the tracks, timers, Web Audio context and in-flight upload. Spoken prompts use an installed local English or Hindi voice when enabled. The recorder cancels synthesis before opening the microphone.

Nginx buffers same-origin uploads with an 11 MiB request ceiling. FastAPI bounds file bytes and PyAV validates the decoded track and duration. The default is 30 seconds and 10 MiB, configurable downwards. One CPU transcription is accepted at a time and inference is bounded to 90 seconds. FastAPI checks `GET /v1/models` before forwarding multipart to `http://speaches:8000/v1/audio/transcriptions`. The default `SPEACHES_MODEL` is `Systran/faster-whisper-medium`. Set it to `Systran/faster-whisper-small` to select Small. Speaches runs CPU INT8 with six threads and one worker. English and Hindi are passed explicitly when selected. Automatic mode omits the language parameter for Hinglish. Install the selected model into the named cache or reuse an existing snapshot. Application requests do not initiate downloads. Audio is transient and neither raw audio nor the original transcript is saved to the database.

FastAPI checks a conservative near-silence threshold on decoded 16 kHz mono samples and forwards the original audio bytes. Speaches independently decodes them to 16 kHz mono and transcribes with an explicit temperature of 0 and VAD enabled. The installed REST route uses faster-whisper's standard beam size and thresholds. Its form exposes temperature, VAD, an optional prompt and hotwords, while beam size, thresholds, previous-text conditioning and repetition controls remain internal. The app validates recognition output before returning it, and rechecks typed or pasted text before parsing and correction. The browser applies the same quality rules for immediate retry and entry feedback.

The parser normalizes common Roman and Devanagari business terms, transliterated catalog aliases, and supported amounts and units. Ambiguous names, catalog collisions and unresolved spoken amounts require clarification. Keep the pinned speech service private to the Compose network. The pinned image has open Python dependency advisories. [Security and limitations](../README.md#security-and-limitations)

## State machine
Phase 2 manual drafts and confirmations call one posting service for all five transaction types. Draft sessions are scoped using an opaque same-origin cookie. The service uses PostgreSQL transactions and locks, and returns replayable receipts. Swagger and ReDoc use local bundles from the frontend image and the same-origin API proxy.

Phase 3 renders the same draft contract in a shared transaction editor. A browser-session record preserves the draft, confirmation key and version before submitting. The UI can recover the original receipt after a lost response. Dashboard totals, range grouping and attribution of receipts are computed in PostgreSQL through the repeatable-read API session. The frontend formats exact decimal strings returned by the API.

Idle → listening → upload and processing → transcript review → pending draft → clarification or correction when needed → shared transaction review → explicit confirmation → acknowledged receipt. Poor audio and integration failures show feedback and manual entry. Two poor-audio retries are available in the recording flow. Pending voice drafts use the existing session cookie, row locking and expiry. The voice correction service updates the selected field and dependent prices, advancing the version and preserving other fields. Two unsuccessful recognized corrections for the same field exhaust its voice attempts. Users can edit the same draft manually or select a catalog candidate. Migration 0004 stores structured voice issues and price provenance alongside existing draft fields.

The reviewed version and idempotency key go through the existing confirmation endpoint and atomic stock and ledger engine. Only the shared confirmation button may submit this request. After an uncertain response, replay uses the saved version and key. A pending draft can be cancelled without stock or ledger changes. Cross-transaction context remains P1.

## Suggested repository
```
frontend/src/{app,components,features,lib,styles}/
backend/app/{api,core,models,schemas,services,voice}/
backend/alembic/
backend/tests/
frontend/tests/
docker-compose.yml
.env.example
README.md
docs/
```
Python services own transaction boundaries with Pydantic, SQLAlchemy 2 and Alembic. Backend tests use unittest, and frontend tests use the Node test runner and Playwright. Health endpoints distinguish liveness, DB readiness and speech readiness. Use Asia/Kolkata for business-day grouping and UTC timestamps. The local CPU benchmark used approximately 7.6 GiB allocated to Docker. Its physical results informed the Phase 4.3 model choice and do not establish general recognition accuracy.

## PWA and connectivity

Vite produces the frontend bundle and a build script generates a service worker from the shell, hashed assets, fonts, manifest and icons. The worker precaches that exact list in a content-versioned cache. It serves app navigations from the matching shell and leaves API requests on the network. Activation removes older AKMVV static caches after every older client closes. The browser shell never reloads an active client to apply an update.

Browser network events and the same-origin database readiness check gate the business views, API client and audio uploader. Financial data is hidden during outages and fetched again on reconnect. Existing session storage retains draft and idempotency state, and the user still confirms explicitly. The API returns `Cache-Control: no-store` through Nginx. There is no mutation queue or background sync.

The separate Android Compose overlay adds a loopback-only HTTPS listener to Nginx. The USB reverse tunnel reaches that same origin on Android and backend requests carry the HTTPS scheme. The default Compose file keeps the frontend on Windows loopback and leaves the other services unpublished. [Local Android setup](../README.md#install-the-pwa-and-test-android)
