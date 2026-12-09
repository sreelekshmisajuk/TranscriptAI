# TranscriptAI — Real-Time Multilingual Speech-to-Text

![Python](https://img.shields.io/badge/Python-3.12-blue?logo=python)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi)
![SQLite](https://img.shields.io/badge/SQLite-Database-003B57?logo=sqlite)
![Gemini](https://img.shields.io/badge/Gemini-Live_API-4285F4?logo=google)
![JavaScript](https://img.shields.io/badge/JavaScript-Frontend-F7DF1E?logo=javascript)
![WebSocket](https://img.shields.io/badge/WebSocket-Real_Time-green)
![Whisper](https://img.shields.io/badge/Faster_Whisper-Local_STT-purple)

## Overview

**TranscriptAI** is a real-time multilingual speech-to-text web application that converts spoken words into text while the user is speaking.

The application supports automatic language recognition, multilingual and code-switched speech, live audio streaming, persistent transcription history and complete CRUD operations.

TranscriptAI integrates the Google Gemini Live API as its primary speech recognition provider and Faster-Whisper as an optional self-hosted alternative.

Users can access the application without creating an account. Guest transcriptions are stored in SQLite through isolated guest sessions, while optional registration enables account-based transcription management.

---

## Assignment Objective

This project was developed as part of a technical assignment to build a real-time speech-to-text web application with the following requirements:

- Convert live microphone input into text in real time.
- Support multilingual speech, including mixed Hindi-English sentences.
- Store transcription records in a relational database.
- Display saved transcriptions in a dashboard.
- Implement Create, Read, Update and Delete operations.
- Integrate a speech recognition service or self-hosted open-source model.

TranscriptAI addresses these requirements through a FastAPI backend, WebSocket-based audio streaming, Gemini Live API integration and SQLite database persistence.

---

## Key Features

### Real-Time Speech-to-Text

- Continuous microphone audio capture.
- WebSocket-based audio streaming.
- Live interim and finalized transcription results.
- Start, Pause, Resume and Stop recording.
- Recording duration tracking.
- Audio input level visualization.
- Final audio processing when recording stops.

### Automatic Language Recognition

- No mandatory language selection.
- Automatic recognition of supported spoken languages.
- Multilingual and mixed-language transcription.
- Support for natural language switching within a recording.
- Unicode-compatible transcription storage and display.
- Post-finalization native-script repair for code-switched segments.

### Transcription Management

- Create and save transcription records.
- View complete transcription history.
- Search by title or transcription content.
- Edit transcription titles and text.
- Delete saved transcriptions.
- Copy transcription text.
- Download transcriptions as TXT files.

### Guest Access

- No mandatory login or registration.
- Full access to Transcription Studio and Transcription History.
- Database-backed guest transcription storage.
- Isolated guest sessions.
- Persistent history within the guest session lifetime.
- Complete CRUD operations without creating an account.

### Optional User Authentication

- User registration and login through dashboard modals.
- Secure password hashing using Scrypt.
- Revocable HttpOnly cookie-based sessions.
- User Profile available after authentication.
- Account-specific transcription history.
- Optional transfer of guest transcriptions to a registered account.
- Logout with restoration of the guest workspace.

### User Interface

- Single-dashboard application.
- Responsive sidebar navigation.
- Light and dark themes.
- Live transcription workspace.
- Searchable transcription history.
- Integrated authentication modals.
- Conditional User Profile navigation.

---

## Technology Stack

| Category | Technologies |
|---|---|
| Programming Language | Python 3.12, JavaScript |
| Backend | FastAPI, Uvicorn |
| Frontend | HTML5, CSS3, Vanilla JavaScript |
| Primary Speech Recognition | Google Gemini Live API |
| Alternative Speech Recognition | Faster-Whisper |
| Real-Time Communication | WebSockets |
| Audio Processing | Web Audio API, AudioWorklet, PCM16LE |
| Database | SQLite |
| Database Access | Python sqlite3 |
| Data Validation | Pydantic |
| HTTP Communication | httpx |
| Authentication | HttpOnly cookie-based sessions |
| Password Security | Scrypt |
| Configuration | python-dotenv |
| Backend Testing | Pytest |
| Frontend Testing | Node.js Test Runner |
| Version Control | Git, GitHub |

---

## System Architecture

```mermaid
flowchart TD
    A[User Microphone] --> B[Browser Web Audio API]
    B --> C[AudioWorklet Processor]
    C --> D[16 kHz Mono PCM Audio]
    D --> E[FastAPI Backend]

    E --> F{Transcription Provider}

    F -->|Gemini| G[Gemini Live WebSocket API]
    F -->|Whisper| H[Local Faster-Whisper Model]

    G --> I[Interim and Final Transcription]
    H --> I

    I --> J[Live Transcription Studio]
    I --> K[Finalization and Script Processing]
    K --> L[(SQLite Database)]

    L --> M[Transcription History]
    M --> N[View, Edit, Search, Delete]

    O[Guest Session or User Account] --> E
    O --> L
```

---

## Application Workflow

1. The user opens TranscriptAI.
2. The application redirects to the dashboard.
3. A secure guest session is initialized when the user is not authenticated.
4. The user opens Transcription Studio.
5. The browser requests microphone permission.
6. AudioWorklet captures and processes microphone input.
7. Audio is streamed to the FastAPI backend.
8. The backend communicates with the configured speech recognition provider.
9. Interim transcription results appear while the user speaks.
10. Finalized transcription segments are processed and persisted.
11. The user stops recording.
12. Remaining audio is processed and the recording is finalized.
13. The user can review, edit, copy or download the transcription.
14. Saved records become available in Transcription History.
15. Users can optionally register or log in to manage an account-based workspace.

---

## Real-Time Transcription Pipeline

### Gemini Live API

The primary transcription provider uses a persistent WebSocket connection between the FastAPI backend and Google Gemini Live.

```text
Microphone
    |
Web Audio API
    |
AudioWorklet Processor
    |
16 kHz Mono PCM16LE Audio
    |
100 ms Audio Frames
    |
FastAPI WebSocket Endpoint
    |
Gemini Live API
    |
Interim and Final Transcription Events
    |
Live Transcript Display
    |
SQLite Persistence
```

### Audio Processing

The browser captures microphone audio using AudioWorklet and converts it into a format suitable for real-time transmission.

Audio configuration:

| Parameter | Value |
|---|---|
| Sample Rate | 16,000 Hz |
| Channels | Mono |
| Audio Encoding | PCM16LE |
| Frame Duration | 100 ms |
| Frame Size | 3,200 bytes |

The audio pipeline includes pre-connection buffering, quiet-speech gain adjustment, audio level monitoring and recording-state management.

### Transcription Processing

The Gemini integration is configured for verbatim transcription with automatic language recognition.

- Interim transcription events update the live preview.
- Finalized transcription segments are displayed immediately.
- Finalized text is processed and stored in SQLite.
- Native-script repair is performed during background finalization.
- Recording completion waits for pending transcription processing.

### Faster-Whisper Alternative

TranscriptAI also supports Faster-Whisper as an optional local speech recognition provider.

This provider uses incremental audio chunk processing rather than a native streaming transcription API.

Default configuration:

- Model: `small`
- Device: `cpu`
- Compute type: `int8`
- Beam size: `1`
- CPU threads: `4`

The local provider allows transcription without requiring a Gemini API key.

---

## Multilingual Transcription

TranscriptAI is designed to recognize supported spoken languages automatically without requiring users to select a language before recording.

Illustrative transcription examples:

| Speech Type | Example |
|---|---|
| English | Hello, how are you today? |
| Hindi | आज मौसम बहुत अच्छा है। |
| Malayalam | ഇന്ന് എനിക്ക് ഒരു മീറ്റിംഗ് ഉണ്ട്. |
| Hindi + English | Hello, आज हमारी meeting कितने बजे है? |
| Malayalam + English | ഇന്ന് എനിക്ക് ഒരു interview ഉണ്ട്. |

These examples demonstrate the intended multilingual behaviour. Actual transcription accuracy depends on the speech recognition provider, microphone quality, background noise and speech clarity.

---

## Dashboard

TranscriptAI uses a single-dashboard architecture.

### Transcription Studio

The primary workspace for recording and transcribing speech.

Features:

- Session title.
- Microphone recording.
- Automatic language recognition.
- Audio visualization.
- Recording controls.
- Recording timer.
- Live transcription display.
- Transcript editing.
- Copy and download actions.

### Transcription History

A database-backed workspace for managing saved transcriptions.

Features:

- Search transcription records.
- View complete transcription content.
- Edit titles and transcription text.
- Delete unwanted records.
- Copy and export transcription content.

### User Profile

Available only after successful authentication.

Displays registered user account information and associated account actions.

### Dashboard Navigation

| Guest Users | Authenticated Users |
|---|---|
| Transcription Studio | Transcription Studio |
| Transcription History | Transcription History |
| Login / Register | User Profile |
| — | Logout |

Authentication is optional. Guest users retain access to all core transcription and history-management functionality.

---

## Project Structure

```text
transcript-ai/
│
├── app.py
├── auth.py
├── gemini_live.py
├── start.ps1
│
├── requirements.txt
├── requirements.lock.txt
├── README.md
├── .env.example
├── .gitignore
│
├── static/
│   ├── dashboard.html
│   ├── dashboard.css
│   ├── app.js
│   ├── account.js
│   ├── theme.js
│   ├── live-recorder.js
│   └── recorder.js
│
├── tests/
│   ├── test_app.py
│   ├── test_auth.py
│   ├── test_gemini.py
│   ├── test_guests.py
│   ├── recorder.test.cjs
│   └── live-recorder.test.cjs
│
├── check_gemini.py
├── fetch_speech_samples.py
├── verify_real_speech.py
│
└── data/
    ├── transcriptions.db
    ├── backups/
    ├── models/
    └── speech-checks/
```

The `.env.example` file should contain configuration placeholders only.

The actual `.env` file, local database, database backups, downloaded models and generated test audio should remain outside version control.

---

## Core Components

| File | Responsibility |
|---|---|
| `app.py` | FastAPI application, database initialization, CRUD APIs, middleware and routing |
| `auth.py` | Authentication, password hashing, guest sessions and account transfer |
| `gemini_live.py` | Gemini WebSocket bridge, transcription events and finalization |
| `dashboard.html` | Main dashboard interface |
| `dashboard.css` | Responsive styling and theme support |
| `app.js` | Recording, transcription rendering, history management and export |
| `account.js` | Authentication modals, session state and dashboard navigation |
| `theme.js` | Theme initialization |
| `live-recorder.js` | Real-time PCM audio capture |
| `recorder.js` | Audio chunk processing for Faster-Whisper |
| `start.ps1` | Windows application launcher |

---

## Database Design

TranscriptAI uses SQLite as its relational database.

Default database location:

```text
data/transcriptions.db
```

SQLite provides persistent relational storage without requiring a separate database server.

### Database Tables

| Table | Purpose |
|---|---|
| `transcripts` | Stores transcription content, metadata and ownership |
| `chunks` | Tracks processed Whisper audio chunks |
| `users` | Stores registered user accounts |
| `sessions` | Stores authenticated session token hashes |
| `guest_sessions` | Stores isolated guest sessions |

### Transcripts Table

| Column | Description |
|---|---|
| `id` | Unique transcription identifier |
| `title` | Transcription title |
| `text` | Complete transcription content |
| `language` | Automatic language recognition mode |
| `duration` | Recording duration |
| `created_at` | Record creation timestamp |
| `updated_at` | Last modification timestamp |
| `user_id` | Registered account ownership |
| `guest_id` | Guest session ownership |

### Entity Relationships

```mermaid
erDiagram
    USERS ||--o{ SESSIONS : has
    USERS o|--o{ TRANSCRIPTS : owns
    GUEST_SESSIONS o|--o{ TRANSCRIPTS : owns
    TRANSCRIPTS ||--o{ CHUNKS : contains

    USERS {
        integer id PK
        string name
        string email
        string password_hash
    }

    SESSIONS {
        string token_hash PK
        integer user_id FK
        datetime expires
    }

    GUEST_SESSIONS {
        string id PK
        string token_hash
        datetime expires
    }

    TRANSCRIPTS {
        integer id PK
        string title
        text text
        string language
        float duration
        datetime created_at
        datetime updated_at
        integer user_id FK
        string guest_id FK
    }

    CHUNKS {
        integer transcript_id PK
        integer sequence PK
    }
```

The application enables SQLite foreign-key enforcement and supports non-destructive schema upgrades.

Transcription ownership is scoped to the current authenticated user or guest session.

---

## API Reference

Interactive API documentation is available through FastAPI Swagger UI:

```text
http://127.0.0.1:8000/docs
```

### Health and Model Configuration

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/health` | Check application and provider configuration |
| POST | `/api/model/prepare` | Prepare the configured transcription provider |

### Authentication

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/auth/session` | Retrieve or initialize session |
| POST | `/api/auth/register` | Register a new user |
| POST | `/api/auth/login` | Authenticate an existing user |
| GET | `/api/auth/me` | Retrieve authenticated user information |
| POST | `/api/auth/logout` | Revoke the authenticated session |
| POST | `/api/auth/transfer-guest` | Transfer guest transcriptions to an account |

### Transcription CRUD

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/transcripts` | Create a transcription |
| GET | `/api/transcripts` | Retrieve transcription history |
| GET | `/api/transcripts?q=keyword` | Search transcription records |
| GET | `/api/transcripts/{id}` | Retrieve a specific transcription |
| PUT | `/api/transcripts/{id}` | Update transcription title or text |
| DELETE | `/api/transcripts/{id}` | Delete a transcription |

### Real-Time Transcription

| Protocol | Endpoint | Description |
|---|---|---|
| WebSocket | `/api/transcripts/{id}/live` | Stream audio to Gemini Live |
| POST | `/api/transcripts/{id}/audio/{sequence}` | Upload an audio chunk to Faster-Whisper |

### WebSocket Events

The live transcription endpoint supports the following events:

| Event | Description |
|---|---|
| `ready` | Transcription connection initialized |
| `audio_status` | Audio input information |
| `interim` | Interim transcription result |
| `final` | Finalized transcription segment |
| `warning` | Audio or processing warning |
| `done` | Recording finalization completed |
| `error` | Transcription or connection error |

Client control messages include:

- `pause`
- `resume`
- `stop`

---

## Authentication and Guest Sessions

TranscriptAI provides optional account authentication while maintaining full guest access to core transcription features.

### Guest Sessions

- Automatically initialized for unauthenticated visitors.
- Identified using HttpOnly session cookies.
- Transcriptions stored in SQLite.
- Isolated transcription history.
- Configured session lifetime of 30 days.

### Registered Accounts

- Email and password authentication.
- Scrypt password hashing.
- Revocable cookie-based sessions.
- Configured authenticated session lifetime of 24 hours.
- Account-specific transcription records.
- Optional guest transcription transfer.

### Security Features

- Password hashing.
- Hashed session tokens.
- HttpOnly cookies.
- Session expiration and revocation.
- Backend ownership validation.
- Same-origin request checks.
- WebSocket origin validation.
- Cross-user and cross-guest data isolation.
- Backend-only API credentials.
- Sanitized transcription provider errors.

---

## Installation and Setup

### Prerequisites

- Python 3.12
- Git
- Modern web browser with microphone support
- Google Gemini API key for Gemini Live mode
- Node.js for JavaScript unit tests (optional)

SQLite is included through Python's standard library. No separate database server is required.

### Step 1: Clone the Repository

```bash
git clone 
cd transcript-ai
```

Replace `YOUR_USERNAME` with the repository owner's GitHub username.

### Step 2: Create a Virtual Environment

Windows PowerShell:

```powershell
py -3.12 -m venv .venv
```

Activate the virtual environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

If PowerShell prevents script execution, use the virtual environment's Python executable directly.

### Step 3: Install Dependencies

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

For the pinned Windows/Python 3.12 dependency configuration, the project also provides `requirements.lock.txt`.

### Step 4: Configure Environment Variables

Create a `.env` file in the project root.

```dotenv
TRANSCRIPTION_PROVIDER=gemini
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-3.5-transcribe-live
GEMINI_REPAIR_MODEL=gemini-3.5-flash-lite

DATABASE_PATH=data/transcriptions.db

WHISPER_MODEL=small
WHISPER_DEVICE=cpu
WHISPER_COMPUTE_TYPE=int8
WHISPER_BEAM_SIZE=1
WHISPER_CPU_THREADS=4
```

Generate a Gemini API key from:

https://aistudio.google.com/apikey

The model identifiers shown above reflect the project's current configuration. Model availability and API access depend on the provider and account configuration.

Never commit the actual `.env` file or API credentials to GitHub.

### Step 5: Run the Application

```powershell
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Alternatively, use the provided Windows launcher:

```powershell
.\start.ps1
```

### Step 6: Open the Dashboard

```text
http://127.0.0.1:8000/dashboard
```

The root URL automatically redirects to the dashboard.

API documentation:

```text
http://127.0.0.1:8000/docs
```

---

## Running with Faster-Whisper

To use the optional local transcription provider, update the `.env` file:

```dotenv
TRANSCRIPTION_PROVIDER=whisper

WHISPER_MODEL=small
WHISPER_DEVICE=cpu
WHISPER_COMPUTE_TYPE=int8
WHISPER_BEAM_SIZE=1
WHISPER_CPU_THREADS=4
```

Ensure Faster-Whisper and its dependencies are installed.

If required:

```powershell
.\.venv\Scripts\python.exe -m pip install faster-whisper
```

Restart the application.

The model may need to download its weights during initial preparation. Local inference performance depends on available CPU, memory and GPU resources.

---

## Testing and Verification

The project includes automated backend tests, JavaScript AudioWorklet tests and real-speech verification utilities.

### Backend Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q
```

Backend test coverage includes:

- Transcription CRUD operations.
- Unicode search.
- Authentication.
- Password hashing.
- Guest session persistence.
- Cross-user and cross-guest isolation.
- WebSocket streaming.
- Gemini transcription configuration.
- Recording finalization.
- Session revocation.
- Audio chunk validation.
- Guest-to-account transcription transfer.
- Legacy database schema preservation.

### JavaScript Syntax Checks

```powershell
node --check static/app.js
node --check static/account.js
node --check static/live-recorder.js
```

### AudioWorklet Unit Tests

```powershell
node --test tests/recorder.test.cjs tests/live-recorder.test.cjs
```

### Gemini API Verification

```powershell
.\.venv\Scripts\python.exe check_gemini.py
```

### Real-Speech Verification

The project includes utilities for evaluating transcription using public human-speech samples from Google FLEURS.

```powershell
.\.venv\Scripts\python.exe fetch_speech_samples.py
.\.venv\Scripts\python.exe verify_real_speech.py
```

These checks require the relevant dependencies, test audio and a valid Gemini configuration.

### Manual Testing

1. Open the dashboard.
2. Allow microphone access.
3. Start recording.
4. Speak a sentence in English.
5. Verify that text appears before recording stops.
6. Repeat with Hindi and Malayalam.
7. Test a mixed Hindi-English sentence.
8. Stop recording and verify finalization.
9. Open Transcription History.
10. Edit and delete saved records.
11. Verify persistence after refreshing the browser.
12. Test registration, login and logout.
13. Verify guest and registered-user data isolation.

---

## Technical Highlights

- Persistent WebSocket communication for live speech recognition.
- Browser-based microphone capture using AudioWorklet.
- PCM16LE audio processing and streaming.
- Automatic language recognition without manual language selection.
- Separate interim and finalized transcription handling.
- Background finalization and database persistence.
- Native-script repair for multilingual transcription segments.
- Idempotent chunk processing for the local transcription provider.
- Secure guest workspaces without mandatory authentication.
- Optional migration of guest records to registered accounts.
- Relational database ownership enforcement.
- Automated backend and audio-processing tests.


## Render Cloud Deployment

TranscriptAI is deployed as a single Python web service on Render using [.python-version](.python-version) (`3.12`) and SQLite storage.

**Live URL:** https://transcriptai-7gcz.onrender.com

### Deployment Configuration

| Setting | Value |
|---|---|
| Platform | Render |
| Service Type | Web Service |
| Runtime | Python 3.12 |
| Branch | `main` |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `python -m uvicorn app:app --host 0.0.0.0 --port $PORT` |
| Health Check Path | `/api/health` |
| Database | SQLite (`data/transcriptions.db`, or `/data/transcriptions.db` with a Render Persistent Disk) |

`requirements.txt` installs the lean cloud runtime (FastAPI, Uvicorn, WebSockets, SQLite, and Gemini Live); `requirements-whisper.txt` is only needed locally for optional `faster-whisper` or `fetch_speech_samples.py`.

### Environment Variables

Configure these in the Render service dashboard:

```dotenv
TRANSCRIPTION_PROVIDER=gemini
GEMINI_API_KEY=gemini_api_key_here
GEMINI_MODEL=gemini-3.5-transcribe-live
GEMINI_REPAIR_MODEL=gemini-3.5-flash-lite
DATABASE_PATH=data/transcriptions.db
PYTHON_VERSION=3.12.10
```

### HTTPS Reverse Proxy & Guest Safeguards

`X-Forwarded-Proto: https` is honored for `Secure` session cookies alongside same-origin checks (`wss://` is selected automatically over HTTPS). Public guest usage limits are enforced via `GUEST_MAX_TRANSCRIPTS` (`50`), `GUEST_MAX_LIVE_SECONDS` (`180`), `GUEST_DAILY_AUDIO_SECONDS` (`900`), and `GUEST_SESSION_RATE_LIMIT` (`120`/hr per IP).

---

