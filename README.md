# AKMVV

Ayush's Kirana Management Via Voice is a local, single-shop kirana demo. Record sales, purchases, expenses, standalone credit and repayments using manual forms or optional local speech recognition. The app shows an editable draft before any transaction posts. The dashboard, inventory, transaction history and Khata share one PostgreSQL database with fictional seed data.

## Run the demo

Install Docker with Docker Compose v2. The first build needs access to image and package registries. From the repository root:

```sh
docker compose config --quiet
docker compose up -d --build --wait
```

Open [AKMVV](http://127.0.0.1:8080). The frontend binds to loopback by default. PostgreSQL, the API and the optional speech service are internal to Docker. The base startup requires no external credentials or downloaded speech model. Copy [.env.example](.env.example) to `.env` only to override local settings. Database initialization settings apply when the volume is first created.

Check [database readiness](http://127.0.0.1:8080/api/v1/health/ready) and [Swagger UI](http://127.0.0.1:8080/api/v1/docs). [Speech readiness](http://127.0.0.1:8080/api/v1/health/speech) returns 503 while the optional service is unavailable. Manual transactions still work. Use `docker compose stop` to keep the demo data. The prototype has no authentication and is intended for local use with fictional data.

## Try a sale and repayment

1. In **Sale**, add 2 kg Rice and 1 kg Sugar at ₹60/kg. Select **Credit** and **Ramesh**. Review the ₹180 total before confirming.
2. In **Khata**, open Ramesh and record a ₹100 cash repayment. Review it and confirm.
3. Inventory should show 23 kg Rice and 14 kg Sugar. Ramesh should owe ₹80. The dashboard should show ₹180 sales, ₹100 cash received, ₹330 outstanding dues, ₹124 cost of goods sold and ₹56 gross profit.

## Optional local voice input

The pinned Speaches CPU image defaults to `Systran/faster-whisper-medium`, INT8, six threads and one worker. Start the optional profile. On an empty cache, install the model explicitly. A normal app launch never triggers the model download.

```sh
docker compose --profile speech up -d --wait
docker compose exec -T backend python -c "import os,httpx; r=httpx.post('http://speaches:8000/v1/models/'+os.environ['SPEACHES_MODEL'],timeout=1800,trust_env=False); r.raise_for_status(); print(r.status_code)"
```

The install needs internet access and the named speech cache survives a container restart. Open **Speak to AKMVV** once [speech readiness](http://127.0.0.1:8080/api/v1/health/speech) returns 200. Choose English, Hindi, or Automatic / Hinglish. Check the transcript and transaction fields, correct errors or use the manual editor, then confirm explicitly. For example, say “Sold two kilos of rice and one kilo of sugar to Ramesh on credit for 180 rupees.” Set `SPEACHES_MODEL=Systran/faster-whisper-small` in `.env` and recreate the backend to use Small. Install the corresponding model first.

## Install the PWA and test Android

In **More → Settings → Install AKMVV**, use the install prompt or Android Chrome’s install menu when offered. The PWA caches the static app shell. When offline it hides financial records and disables recording and saves. On reconnect it fetches current data. Pending drafts require explicit confirmation. When an update is ready, finish your draft or recording and close all app windows before reopening.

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

The MVP passed 50 backend tests and 27 browser tests, plus TypeScript, lint, build and Alembic checks. Physical Android acceptance covered home-screen installation, microphone input, keyboard interaction, the sale and repayment, and offline recovery. File-backed speech tests use user-provided synthetic recordings.

For backend integration tests, start a fresh isolated Compose project with `POSTGRES_DB=akmvv_phase2_verify` and run:

```sh
docker compose -p akmvv-verify exec -T -e AKMVV_INTEGRATION_TESTS=1 -e AKMVV_PHASE2_TESTS=1 backend python -m unittest discover -s tests -v
docker compose -p akmvv-verify exec -T backend alembic current --check-heads
docker compose -p akmvv-verify exec -T backend alembic check
```

Frontend checks use Node.js 24 and the lockfile. The browser suites use Microsoft Edge by default. For isolated write tests, use port 8082 and `AKMVV_PHASE3_WRITES=1` for `test:phase3`, port 8083 and `AKMVV_VOICE_WRITES=1` for `test:voice`, or port 8087 and `AKMVV_PWA_WRITES=1` for `test:pwa`. Each suite expects its own fresh database and `AKMVV_TEST_ORIGIN` set to the corresponding `http://127.0.0.1` origin. `test:voice-live` uses port 8084, `AKMVV_VOICE_LIVE_WRITES=1`, the local model and the WAV paths in `AKMVV_SALE_WAV` and `AKMVV_REPAYMENT_WAV`.

```sh
npm --prefix frontend ci
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run build
```

## Security and limitations

The local frontend and backend dependency audits found no known vulnerabilities at MVP acceptance. A separate audit of the pinned optional Speaches image flagged Python dependencies including Starlette, python-multipart, Gradio and Pillow. Those advisories remain open, and container OS packages were outside that audit. Keep Speaches private to Docker. The app needs no external AI service. Recognition and installed speech feedback voices vary by device, language and recording conditions.

[Architecture](docs/ARCHITECTURE.md) · [Database](docs/DATABASE.md) · [API](docs/API.md) · [Design](docs/DESIGN.md) · [Product requirements](docs/PRD.md) · [Roadmap](docs/ROADMAP.md)
