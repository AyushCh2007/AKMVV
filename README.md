# AKMVV

**Ayush's Kirana Management Via Voice**

A voice-first, multilingual business management application designed for small Indian kirana merchants.

AKMVV helps merchants manage everyday business operations without relying entirely on traditional keyboard-based accounting software. Merchants can speak naturally in English, Hindi or Hinglish, review the interpreted transaction and explicitly confirm it before any financial records are changed.

## Key features

- Voice-assisted and manual transaction recording
- Sales, purchases and expense management
- Digital Khata with customer credit and repayments
- Inventory management and configurable low-stock alerts
- Contextual voice repayment follow-ups
- Read-only voice queries for stock and customer balances
- Editable transcripts and selectable clarification suggestions
- Optional multilingual spoken feedback
- Dashboard with sales, expenses and estimated profit
- Filtered transaction history and CSV export
- Installable Android and desktop PWA
- Offline protection, draft recovery and safe application updates
- Responsive Midnight Neo-Kirana visual design

## Technology stack

| Layer | Technology |
|---|---|
| Frontend | React, TypeScript, Vite, Tailwind CSS |
| Backend | FastAPI, Python, SQLAlchemy |
| Database | PostgreSQL 16, Alembic |
| Speech recognition | Local faster-whisper-medium through Speaches |
| Deployment | Docker Compose, Nginx |
| Application | Progressive Web App |

The application runs locally with fictional demonstration data. No external API keys or paid AI services are required. Speech recognition is optional.


## Run the demo

Install Docker with Docker Compose v2. The first build needs access to image and package registries. From the repository root:

```sh
docker compose config --quiet
docker compose up -d --build --wait
```

Open [AKMVV](http://127.0.0.1:8080). The frontend binds to loopback by default. PostgreSQL, the API and the optional speech service are internal to Docker. The base startup requires no external credentials or downloaded speech model. Copy [.env.example](.env.example) to `.env` only to override local settings. Database initialization settings apply when the volume is first created.

Check [database readiness](http://127.0.0.1:8080/api/v1/health/ready) and [Swagger UI](http://127.0.0.1:8080/api/v1/docs). [Speech readiness](http://127.0.0.1:8080/api/v1/health/speech) returns 503 while the optional service is unavailable. Manual transactions still work. Use `docker compose stop` to keep the demo data.

## Fictional demo data

Fresh databases default to the rich seed with 72 products, 36 fictional customers and approximately 90 days of sales, purchases, expenses and customer ledger activity. The generator uses seed `61407` and anchors business dates to startup in Asia/Kolkata. Set `AKMVV_SEED_REFERENCE_DATE` to an ISO date such as `2026-11-30` to reproduce that period. Contact fields are blank.

Initialization is atomic and preserves existing shops. Use an unused Compose project name and port for another fresh demo. To verify a newly seeded rich database before making transactions, run `docker compose exec -T backend python -m app.core.verify_demo_seed`. For the original acceptance fixture, set `AKMVV_SEED_MODE=minimal` before starting a fresh isolated project.

## Try a sale and repayment

1. In **Sale**, add 2 kg Rice and 1 kg Sugar at ₹60/kg. Select **Credit** and **Ramesh**. Review the ₹180 total before confirming.
2. In **Khata**, open Ramesh and record a ₹100 cash repayment. Review it and confirm.
3. Inventory should show 23 kg Rice and 14 kg Sugar. Ramesh should owe ₹80. With the rich seed, Rice crosses its 24 kg alert threshold. The transaction adds ₹180 to prior sales and the repayment adds ₹100 to prior cash receipts.

## Optional local voice input

The pinned Speaches CPU image defaults to `Systran/faster-whisper-medium`, INT8, six threads and one worker. Start the optional profile. On an empty cache, install the model explicitly. A normal app launch never triggers the model download.

```sh
docker compose --profile speech up -d --wait
docker compose exec -T backend python -c "import os,httpx; r=httpx.post('http://speaches:8000/v1/models/'+os.environ['SPEACHES_MODEL'],timeout=1800,trust_env=False); r.raise_for_status(); print(r.status_code)"
```

The install needs internet access and the named speech cache survives a container restart. Open **Speak to AKMVV** once [speech readiness](http://127.0.0.1:8080/api/v1/health/speech) returns 200. Choose English, Hindi, or Automatic / Hinglish. Check the transcript and transaction fields, correct errors or use the manual editor, then confirm explicitly. For example, say “Sold two kilos of rice and one kilo of sugar to Ramesh on credit for 180 rupees.” Set `SPEACHES_MODEL=Systran/faster-whisper-small` in `.env` and recreate the backend to use Small. Install the corresponding model first.

## Install the PWA and test Android

In **More → Settings → Install AKMVV**, use the install prompt or Android Chrome’s install menu when offered. The PWA caches the static app shell. When offline it hides financial records and disables recording, saves and CSV export. On reconnect it fetches current data. Pending drafts require explicit confirmation. When an update is ready, use **Update and reload**, or choose **Later** and return to it from Settings. Finish your recording, draft or pending save first. Close other AKMVV windows if prompted. An older Phase 6 installation may require one initial close and reopen to receive the updater.

For a physical Android microphone test, use a temporary HTTPS listener over ADB USB reverse. Use Windows PowerShell 7, OpenSSL 3 and Android Platform Tools. Use a fresh isolated project so the test has its own data.

```powershell
$project = 'akmvv-android-' + (New-Guid).ToString('N').Substring(0, 8)
$env:AKMVV_PORT = '8086'
$env:AKMVV_ANDROID_TLS_DIR = & ./scripts/New-AkmvvAndroidCertificate.ps1
$compose = @('--env-file','.env.example','-f','docker-compose.yml','-f','docker-compose.android.yml','-p',$project)
docker compose @compose up -d --build --wait
adb devices -l
adb reverse tcp:8443 tcp:8443
adb push (Join-Path $env:AKMVV_ANDROID_TLS_DIR 'AKMVV-Android-Test-CA.cer') /sdcard/Download/AKMVV-Android-Test-CA.cer
```

On your phone, enable USB debugging for this connection and approve the computer. Install the transferred **AKMVV Android Test CA** under Android's user certificate settings. Open **https://localhost:8443/** in Chrome and continue once the browser accepts the certificate. Use the app menu to install AKMVV. For microphone transcription, run `docker compose @compose --profile speech up -d --wait speaches` and run the model install command above using `docker compose @compose exec` against this project. For an offline test physically unplug USB, turn on airplane mode and check that Wi-Fi is off.

After testing, remove only **AKMVV Android Test CA** and the transferred `.cer` file from the phone. While connected, use `adb reverse --remove tcp:8443` if the mapping is still listed, then disable USB debugging. Run `docker compose @compose --profile speech down` to remove this project's containers and network while preserving volumes. Delete the four generated files in the test TLS directory and remove the directory once it is empty. The files are `localhost.pem`, `localhost-key.pem`, `root.pem` and `AKMVV-Android-Test-CA.cer`.

## Verification

The v1.0.0 release candidate passed 79 backend tests and 47 browser tests with zero failures or skips. TypeScript, ESLint, production build, service worker syntax, Docker Compose, Nginx and Alembic checks passed. Physical Android testing verified microphone input, transaction review, contextual repayment, inventory and ledger reconciliation, CSV export, offline protection and draft recovery. Synthetic speech fixtures required explicit transcript corrections. Recognition accuracy varies by device, speaker and environment.

For backend integration tests, start a fresh isolated Compose project with `POSTGRES_DB=akmvv_phase2_verify` and `AKMVV_SEED_MODE=minimal`, then run:

```sh
docker compose -p akmvv-verify exec -T -e AKMVV_INTEGRATION_TESTS=1 -e AKMVV_PHASE2_TESTS=1 backend python -m unittest discover -s tests -v
docker compose -p akmvv-verify exec -T backend alembic current --check-heads
docker compose -p akmvv-verify exec -T backend alembic check
```

Frontend checks use Node.js 24 and the lockfile. The browser suites use Microsoft Edge by default. For isolated write tests, use port 8082 and `AKMVV_PHASE3_WRITES=1` for `test:phase3`, port 8083 and `AKMVV_VOICE_WRITES=1` for `test:voice`, or port 8087 and `AKMVV_PWA_WRITES=1` for `test:pwa`. Use a fresh minimal database for each suite and set `AKMVV_TEST_ORIGIN` to the corresponding `http://127.0.0.1` origin. `test:voice-live` uses port 8084, `AKMVV_VOICE_LIVE_WRITES=1`, the local model and the synthetic WAV paths in `AKMVV_SALE_WAV` and `AKMVV_REPAYMENT_WAV`. Run the read-only `test:ui` suite on either seed.

```sh
npm --prefix frontend ci
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run build
```

## Security and limitations

AKMVV is a local, single-shop demo with no authentication. Anyone who can reach the app can use the fictional shop. Keep the frontend on loopback and the optional Speaches service private to Docker. The default database credentials are local demo settings. The pinned speech image has open Python dependency advisories, including Starlette, python-multipart, Gradio and Pillow. Container OS packages were outside that audit. The speech profile is optional, and manual workflows work with it off.

The backend base image includes a version of pip with open installation advisories. Standard startup uses the built image and the API has no package installation path. Build with a trusted package registry. The dependency scans cover known advisories for the package inventories checked.

[Architecture](docs/ARCHITECTURE.md) | [Database](docs/DATABASE.md)
