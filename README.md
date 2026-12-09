# TranscriptAI — Real-Time Multilingual Transcription

Python/FastAPI + **SQLite** dashboard with **Google Gemini Live transcription** (`gemini-3.5-transcribe-live`). The local faster-whisper implementation remains available as an explicit alternative.

## Technology Stack

- **Frontend:** Static HTML, CSS, and vanilla JavaScript (`static/`)
- **Backend:** Python, FastAPI, Uvicorn, Pydantic
- **Relational Database:** **SQLite** (`data/transcriptions.db` by default, via Python `sqlite3`)
- **Speech-to-Text:** Google Gemini Live API (`gemini-3.5-transcribe-live`), with optional local `faster-whisper`

## Start on this computer

The **Transcription Dashboard** (`/dashboard`) is the default application entry point (`/` redirects to `/dashboard`). Standalone Home, Login, and Register pages have been removed; Login and Register are optional modals inside the dashboard. Legacy URLs (`/home`, `/history`, `/profile`, `/login`, `/register`) redirect into the dashboard. Start with `./start.ps1`, which also handles this computer's missing original Python installation using the installed compatible runtime.

Guest users can immediately access **Transcription Studio** and **Transcription History** with full CRUD and SQLite persistence via an HttpOnly `transcriptai_guest` session cookie. Accounts are completely optional: when signed in, **User Profile** appears in the sidebar and accounts use scrypt password hashes with revocable HttpOnly `transcriptai_session` cookies. API and WebSocket access are isolated per guest session or authenticated user. Signing out revokes the account session and restores the guest workspace.

Existing recordings without an owner (`user_id` and `guest_id` both `NULL`) remain preserved in SQLite, unassigned and inaccessible through guest or account APIs. They are never automatically reassigned when a user registers or starts a guest session.

Dependencies are installed. From the project directory:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open http://localhost:8000 in current Chrome or Edge. Restart the server and hard-refresh the browser after updating configuration or code. Keep the terminal open; Ctrl+C stops the server.

For a fresh checkout (Python 3.10+):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Enter your own key in `.env`. Do not overwrite an existing configured `.env`. On macOS/Linux use `.venv/bin/python` instead. `requirements.lock.txt` records packages from the Windows/Python 3.12 setup; use `requirements.txt` across platforms.

## Configuration

The backend reads the root `.env` automatically at startup:

```dotenv
TRANSCRIPTION_PROVIDER=gemini
GEMINI_API_KEY=your_key_here
GEMINI_MODEL=gemini-3.5-transcribe-live
```

Shell environment variables take precedence over `.env`. The key stays on the backend, is never returned to the browser, and is excluded from Git. Do not publish this file.

Verify the key and model access without sending audio:

```powershell
.\.venv\Scripts\python.exe check_gemini.py
```

This prints only a success message or sanitized status, never credentials. A successful setup does not measure microphone accuracy or latency.

## Record and manage history

1. Enter a session name and choose your microphone. Language detection is automatic; there are no forced language hints.
2. Click Start recording and allow microphone access. The backend connects to Google before streaming starts.
3. Speak normally and check that the microphone level moves. If it stays flat, choose the correct microphone and check mute/input volume. Audio streams in 100 ms frames. Interim text is a live preview; finalized text is saved to SQLite.
4. Use Pause to flush pending audio and suspend capture, then Resume to continue the same session. Click Stop recording and wait for finalization. A warning appears if it takes longer than 15 seconds; the final phrase may then be incomplete.
5. Search, view, edit or delete saved entries. Create text entry adds manual text. Copy and Download export the current finalized transcript.

## Architecture

`Microphone → mono 16 kHz PCM → backend WebSocket → Gemini Live → interim preview / finalized SQLite text → dashboard`

Gemini receives microphone audio through the backend. An internet connection is required, and usage is subject to your Google project's quota and billing. No microphone audio is written to disk by this application. Google processing is not self-hosted or open-source.

The backend requests VERBATIM output, appends finalized segments, and checks browser WebSocket origins against the app host. Language hints are always empty, including for sessions created with older language selections. Gemini detects the spoken languages automatically. If the connection fails, finalized text remains saved; unfinalized audio can be lost. Session resumption and replay are not implemented. The app stops capture if the outgoing WebSocket backs up by more than two seconds. There is no silent fallback to Whisper.

Official reference: https://ai.google.dev/gemini-api/docs/live-api/live-transcribe

## Local Whisper alternative

Set `TRANSCRIPTION_PROVIDER=whisper` in `.env` and restart. The default is multilingual Whisper small on CPU with int8 inference. The first use downloads weights, cached in `data/models`; cached weights can run offline.

Whisper uses pause-aware chunks (minimum 1.2 seconds, about 450 ms quiet, maximum eight seconds). It is near-real-time chunked inference, not the Gemini streaming path. Speed and mixed-language accuracy depend on hardware and audio quality. Pending chunks stay in tab memory for retry; closing the tab loses them.

| Variable | Default | Purpose |
| --- | --- | --- |
| WHISPER_MODEL | small | Multilingual model name or local path |
| WHISPER_DEVICE | cpu | cpu or cuda |
| WHISPER_COMPUTE_TYPE | int8 | Compute precision |
| WHISPER_BEAM_SIZE | 1 | More candidates trade speed for potential accuracy |
| WHISPER_CPU_THREADS | 4 | CPU inference threads |
| DATABASE_PATH | data/transcriptions.db | SQLite file, for both providers |

## Database and deployment

TranscriptAI uses **SQLite** as its relational database (`data/transcriptions.db` by default, or `DATABASE_PATH`). Existing SQLite databases are preserved and upgraded non-destructively in place:

- `transcripts` — stores `id`, `title`, `text`, `language`, `duration`, `created_at`, `updated_at`, `user_id`, and `guest_id`.
- `chunks` — tracks Whisper retry chunk IDs (`transcript_id`, `sequence`) with a foreign key to `transcripts(id)` and `ON DELETE CASCADE`.
- `users` — stores optional registered accounts (`id`, `name`, `email`, `password_hash`).
- `sessions` — stores revocable account session token hashes (`token_hash`, `user_id`, `expires`) with a foreign key to `users(id)` and `ON DELETE CASCADE`.
- `guest_sessions` — stores revocable guest session token hashes (`id`, `token_hash`, `expires`) so guest transcriptions persist in SQLite across browser refreshes and server restarts.

Gemini finals are persisted to SQLite as they arrive. Avoid editing a recording in another tab while it is active.

Use one server worker. Guest session isolation, account authentication, and per-owner authorization are implemented. HTTPS and abuse controls are needed before shared hosting. Remote browser microphone use requires HTTPS.

## API

Swagger: http://localhost:8000/docs

- GET /api/health — provider, model and configuration status (no secrets)
- POST /api/model/prepare — validate Gemini configuration or load Whisper
- GET /api/auth/session — current user or guest session status (issues `transcriptai_guest` cookie when absent)
- POST /api/auth/register — create optional account `{name, email, password}`
- POST /api/auth/login — sign in and issue HttpOnly `transcriptai_session` cookie
- GET /api/auth/me — authenticated user profile (`401` when signed out / guest)
- POST /api/auth/logout — revoke account session and restore guest session
- POST /api/auth/transfer-guest — explicitly move current guest transcripts to the signed-in account
- GET /api/transcripts?q=... — history search (scoped to current guest or user)
- POST /api/transcripts — create `{title, text, language}`
- GET /api/transcripts/{id} — retrieve
- PUT /api/transcripts/{id} — edit
- DELETE /api/transcripts/{id} — delete
- WS /api/transcripts/{id}/live — Gemini binary PCM frames; send `{"type":"stop"}` to finalize
- POST /api/transcripts/{id}/audio/{sequence} — Whisper WAV chunks, max 15 seconds / 500 KB

WebSocket events: ready, audio_status, interim, final, warning, done, error. Final events contain the current authoritative text immediately, with `persisted: false` while ordered database writes finish; done confirms the persisted record. Interim/final events include monotonically increasing revision IDs and first-text/update-gap timing metadata. Client controls include pause, resume and stop.

The microphone meter shows browser capture level; received-audio seconds confirm backend receipt. Development logs record frame counts, format, session setup and event sizes without audio, transcripts or credentials.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
node --check static/app.js
node --check static/account.js
node --check static/live-recorder.js
node --check static/recorder.js
node --check static/theme.js
node --test tests/recorder.test.cjs tests/live-recorder.test.cjs
```

Tests mock external inference to cover CRUD, Unicode persistence, streaming finalization, interim handling, secret sanitization, origin checks, retries and audio frame integrity. `check_gemini.py` separately verifies real service access without audio. Microphone accuracy still needs a live recording trial.

For separate real-service verification, run `fetch_speech_samples.py` and then `verify_real_speech.py` with the server running. These download human-recorded Google FLEURS samples, stream them in real time through the backend to Gemini, verify persistence and remove their own temporary records. They require network access and Gemini quota. Results are saved in `data/speech-checks/results.json`.
