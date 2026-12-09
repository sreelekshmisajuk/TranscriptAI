"""Local, single-user multilingual transcription service."""
import io
import logging
import os
import sqlite3
import threading
import time
import wave
import re
from contextlib import closing, contextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from dotenv import load_dotenv

ROOT = Path(__file__).parent
load_dotenv(ROOT / ".env")
PROVIDER = os.getenv("TRANSCRIPTION_PROVIDER", "whisper")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-transcribe-live")
DB = Path(os.getenv("DATABASE_PATH", str(ROOT / "data" / "transcriptions.db")))
MODEL = os.getenv("WHISPER_MODEL", "small")
DEVICE = os.getenv("WHISPER_DEVICE", "cpu")
BEAM_SIZE = int(os.getenv("WHISPER_BEAM_SIZE", "1"))
engine = None
engine_lock = threading.Lock()
app = FastAPI(title="TranscriptAI")

from auth import register_auth, session_owner, owner_column, ensure_guest, set_guest_cookie, same_origin


@app.middleware('http')
async def prevent_stale_frontend(request, call_next):
    path = request.url.path
    obsolete = {'/static/index.html': '/dashboard#studio', '/static/auth.html': '/dashboard?auth=login#studio', '/home': '/dashboard#studio'}
    if request.method in ('GET', 'HEAD') and path in obsolete:
        return RedirectResponse(obsolete[path], status_code=303)
    if request.method not in ('GET', 'HEAD', 'OPTIONS') and not same_origin(request):
        return JSONResponse({'detail': 'Cross-origin request rejected'}, status_code=403)
    protected = path.startswith('/api/transcripts') or path == '/api/model/prepare'
    guest_token = None
    if protected or path in ('/dashboard', '/static/dashboard.html'):
        with database() as conn:
            owner = session_owner(conn, request.cookies)
            if not owner:
                if protected:
                    return JSONResponse({'detail': 'Your session expired. Refresh the dashboard to start a new guest session.'}, status_code=401)
                try:
                    owner, guest_token = ensure_guest(conn, request)
                except HTTPException as exc:
                    return JSONResponse({'detail': exc.detail}, status_code=exc.status_code)
            request.state.user = owner
            match = re.match(r'^/api/transcripts/(\d+)(?:/|$)', path)
            if match and not conn.execute(f'SELECT 1 FROM transcripts WHERE id=? AND {owner_column(owner)}=?', (int(match[1]), owner['id'])).fetchone():
                return JSONResponse({'detail': 'Transcription not found'}, status_code=404)
    response = await call_next(request)
    set_guest_cookie(response, request, guest_token)
    if path == '/' or path.startswith(('/static/', '/api/')):
        response.headers['Cache-Control'] = 'no-store'
    return response


@contextmanager
def database():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB, timeout=30)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("""CREATE TABLE IF NOT EXISTS transcripts (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, text TEXT NOT NULL DEFAULT '',
            language TEXT NOT NULL DEFAULT 'auto', duration REAL NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS chunks (
            transcript_id INTEGER REFERENCES transcripts(id) ON DELETE CASCADE,
            sequence INTEGER, PRIMARY KEY(transcript_id, sequence))""")
        if 'user_id' not in {row['name'] for row in conn.execute('PRAGMA table_info(transcripts)')}:
            conn.execute('ALTER TABLE transcripts ADD COLUMN user_id INTEGER')
        if 'guest_id' not in {row['name'] for row in conn.execute('PRAGMA table_info(transcripts)')}:
            conn.execute('ALTER TABLE transcripts ADD COLUMN guest_id INTEGER')
        conn.execute('CREATE TABLE IF NOT EXISTS guest_sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, token_hash TEXT NOT NULL UNIQUE, expires REAL NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS guest_usage (guest_id INTEGER PRIMARY KEY REFERENCES guest_sessions(id) ON DELETE CASCADE, audio_seconds REAL NOT NULL DEFAULT 0, window_started REAL NOT NULL DEFAULT 0)')
        conn.execute('CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires REAL NOT NULL)')
        yield conn


class Transcript(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(default="", max_length=200000)
    language: str = 'auto'

    @field_validator('language', mode='before')
    @classmethod
    def automatic_language(cls, value):
        # Older browser tabs may still send a selection; never force a language.
        return 'auto'


def get_record(conn, record_id):
    row = conn.execute("SELECT * FROM transcripts WHERE id=?", (record_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Transcription not found")
    return dict(row)


@app.get("/api/health")
def health():
    if PROVIDER == "gemini":
        return {"status": "ok", "provider": "gemini", "model": GEMINI_MODEL,
                "device": "Google Live API", "loaded": False,
                "configured": bool(os.getenv("GEMINI_API_KEY"))}
    return {"status": "ok", "provider": "whisper", "model": MODEL, "device": DEVICE,
            "beam_size": BEAM_SIZE, "loaded": engine is not None}


def load_engine():
    """Caller holds engine_lock. Prefer cached weights without a network check."""
    global engine
    if engine is None:
        from faster_whisper import WhisperModel
        from huggingface_hub.errors import LocalEntryNotFoundError
        options = dict(device=DEVICE,
                       compute_type=os.getenv("WHISPER_COMPUTE_TYPE", "int8"),
                       cpu_threads=int(os.getenv("WHISPER_CPU_THREADS", "4")),
                       download_root=str(ROOT / "data" / "models"))
        try:
            engine = WhisperModel(MODEL, local_files_only=True, **options)
        except LocalEntryNotFoundError:
            engine = WhisperModel(MODEL, **options)
    return engine


@app.post("/api/model/prepare")
def prepare_model():
    if PROVIDER == "gemini":
        if not os.getenv("GEMINI_API_KEY"):
            raise HTTPException(503, "Set GEMINI_API_KEY in the backend .env file and restart.")
        return health()
    with engine_lock:
        try:
            load_engine()
        except Exception as exc:
            logging.exception("Model preparation failed")
            raise HTTPException(503, "Cannot load the speech model. Check the server logs and model download access.") from exc
    return health()


@app.get("/api/transcripts")
def list_records(request: Request, q: str = ""):
    with database() as conn:
        return [dict(row) for row in conn.execute(
            f"SELECT * FROM transcripts WHERE {owner_column(request.state.user)}=? AND (title LIKE ? OR text LIKE ?) ORDER BY id DESC",
            (request.state.user['id'], f"%{q[:200]}%", f"%{q[:200]}%"))]


@app.post("/api/transcripts", status_code=201)
def create_record(value: Transcript, request: Request):
    with database() as conn:
        if request.state.user.get('guest'):
            max_guest_transcripts = int(os.getenv('GUEST_MAX_TRANSCRIPTS', '50'))
            count = conn.execute('SELECT COUNT(*) FROM transcripts WHERE guest_id=?', (request.state.user['id'],)).fetchone()[0]
            if count >= max_guest_transcripts:
                raise HTTPException(429, f'Guest workspace limit ({max_guest_transcripts} transcriptions) reached. Delete old entries or create an account.')
        cursor = conn.execute(f"INSERT INTO transcripts(title,text,language,{owner_column(request.state.user)}) VALUES(?,?,?,?)",
                              (value.title.strip() or "Untitled session", value.text, value.language, request.state.user['id']))
        return get_record(conn, cursor.lastrowid)


@app.get("/api/transcripts/{record_id}")
def read_record(record_id: int):
    with database() as conn:
        return get_record(conn, record_id)


@app.put("/api/transcripts/{record_id}")
def update_record(record_id: int, value: Transcript):
    with database() as conn:
        get_record(conn, record_id)
        conn.execute("UPDATE transcripts SET title=?, text=?, language=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                     (value.title.strip() or "Untitled session", value.text, value.language, record_id))
        return get_record(conn, record_id)


@app.delete("/api/transcripts/{record_id}", status_code=204)
def delete_record(record_id: int):
    with database() as conn:
        get_record(conn, record_id)
        conn.execute("DELETE FROM transcripts WHERE id=?", (record_id,))


def recognize(audio, language):
    import numpy as np
    model = load_engine()
    # Browser chunks have a validated PCM format; decode directly, avoiding
    # container-decoder version differences and unnecessary re-sampling.
    with wave.open(io.BytesIO(audio)) as wav:
        samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2').astype(np.float32) / 32768.0
    segments, _ = model.transcribe(samples, task="transcribe",
                                    language=None,
                                    initial_prompt=None,
                                    beam_size=BEAM_SIZE, best_of=1, temperature=0.0,
                                    vad_filter=True,
                                    condition_on_previous_text=False)
    return " ".join(s.text.strip() for s in segments).strip()


def process_chunk(record_id, sequence, audio):
    # Serialize model access and duplicate detection; retries never append twice.
    with engine_lock:
        with database() as conn:
            record = get_record(conn, record_id)
            if conn.execute("SELECT 1 FROM chunks WHERE transcript_id=? AND sequence=?", (record_id, sequence)).fetchone():
                return record
        try:
            with wave.open(io.BytesIO(audio)) as wav:
                if wav.getnchannels() != 1 or wav.getsampwidth() != 2 or wav.getframerate() != 16000:
                    raise ValueError("Expected mono 16-bit PCM WAV at 16 kHz")
                duration = wav.getnframes() / 16000
                if not 0 < duration <= 15:
                    raise ValueError("Audio chunks must be between 0 and 15 seconds")
                if len(wav.readframes(wav.getnframes())) != wav.getnframes() * 2:
                    raise ValueError("Incomplete WAV data")
        except (wave.Error, EOFError, ValueError) as exc:
            raise HTTPException(400, str(exc) or "Invalid WAV audio") from exc
        try:
            started = time.perf_counter()
            text = recognize(audio, record["language"])
            inference_seconds = time.perf_counter() - started
        except Exception as exc:
            logging.exception("Speech recognition failed")
            raise HTTPException(503, "Speech model unavailable. Check server logs and model download access, then retry.") from exc
        with database() as conn:
            get_record(conn, record_id)
            conn.execute("INSERT INTO chunks VALUES (?,?)", (record_id, sequence))
            conn.execute("UPDATE transcripts SET text=trim(text || ' ' || ?), duration=duration+?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                         (text, duration, record_id))
            result = get_record(conn, record_id)
            result["processing_seconds"] = round(inference_seconds, 2)
            result["audio_seconds"] = round(duration, 2)
            return result


@app.post("/api/transcripts/{record_id}/audio/{sequence}")
async def audio_chunk(record_id: int, sequence: int, request: Request):
    if PROVIDER == "gemini":
        raise HTTPException(409, "Gemini requires the live WebSocket. Refresh the dashboard.")
    if sequence < 0:
        raise HTTPException(400, "Invalid sequence")
    audio = bytearray()
    async for part in request.stream():
        audio.extend(part)
        if len(audio) > 500000:
            raise HTTPException(413, "Audio chunk too large")
    return await run_in_threadpool(process_chunk, record_id, sequence, bytes(audio))


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


from gemini_live import register_live_routes
register_live_routes(app, database, get_record, lambda: PROVIDER, GEMINI_MODEL, session_owner)
register_auth(app, database, ROOT)


@app.get("/")
def index():
    return RedirectResponse("/dashboard", status_code=303)


@app.get("/dashboard")
def dashboard():
    return FileResponse(ROOT / "static" / "dashboard.html", headers={"Cache-Control": "no-store"})


@app.get('/history')
def history_redirect():
    return RedirectResponse('/dashboard#history', status_code=303)


@app.get('/profile')
def profile_redirect():
    return RedirectResponse('/dashboard#profile', status_code=303)
