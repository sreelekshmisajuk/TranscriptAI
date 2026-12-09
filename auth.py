"""Password accounts and revocable, opaque database sessions."""
import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
import time
from urllib.parse import urlparse
from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse, JSONResponse
from pydantic import BaseModel, Field, field_validator


_guest_rate_lock = threading.Lock()
_guest_rate_windows = {}


def is_https(request):
    proto = request.headers.get('x-forwarded-proto', '').split(',')[0].strip().lower()
    return request.url.scheme == 'https' or proto == 'https'


def client_ip(request):
    forwarded = request.headers.get('x-forwarded-for', '').split(',')[0].strip()
    return forwarded or (request.client.host if request.client else 'unknown')


def _check_guest_rate(request):
    limit = int(os.getenv('GUEST_SESSION_RATE_LIMIT', '120'))
    if limit <= 0:
        return
    ip = client_ip(request)
    now = time.time()
    with _guest_rate_lock:
        timestamps = [ts for ts in _guest_rate_windows.get(ip, ()) if now - ts < 3600]
        if len(timestamps) >= limit:
            _guest_rate_windows[ip] = timestamps
            raise HTTPException(429, 'Too many guest sessions from this network. Please wait or sign in.')
        timestamps.append(now)
        _guest_rate_windows[ip] = timestamps


def same_origin(request):
    origin = request.headers.get('origin')
    return request.headers.get('sec-fetch-site') != 'cross-site' and (not origin or urlparse(origin).netloc == request.headers.get('host'))


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    return salt + ':' + digest


def session_user(conn, token):
    if not token:
        return None
    row = conn.execute('SELECT users.id, name, email FROM sessions JOIN users ON users.id=sessions.user_id WHERE token_hash=? AND expires>?',
                       (hashlib.sha256(token.encode()).hexdigest(), time.time())).fetchone()
    return dict(row) if row else None


def session_guest(conn, token):
    if not token:
        return None
    row = conn.execute('SELECT id FROM guest_sessions WHERE token_hash=? AND expires>?',
                       (hashlib.sha256(token.encode()).hexdigest(), time.time())).fetchone()
    return {'id': row['id'], 'guest': True} if row else None


def session_owner(conn, cookies):
    return session_user(conn, cookies.get('transcriptai_session')) or session_guest(conn, cookies.get('transcriptai_guest'))


def owner_column(owner):
    return 'guest_id' if owner.get('guest') else 'user_id'


def ensure_guest(conn, request):
    guest = session_guest(conn, request.cookies.get('transcriptai_guest'))
    if guest:
        return guest, None
    _check_guest_rate(request)
    token = secrets.token_urlsafe(32)
    cursor = conn.execute('INSERT INTO guest_sessions(token_hash,expires) VALUES(?,?)',
                          (hashlib.sha256(token.encode()).hexdigest(), time.time() + 86400 * 30))
    return {'id': cursor.lastrowid, 'guest': True}, token


def set_guest_cookie(response, request, token):
    if token:
        response.set_cookie('transcriptai_guest', token, httponly=True, secure=is_https(request),
                            samesite='lax', max_age=86400 * 30, path='/')


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator('email')
    @classmethod
    def email_address(cls, value):
        value = value.strip().lower()
        if value.count('@') != 1 or not all(value.split('@')) or '.' not in value.split('@')[1] or any(c.isspace() for c in value):
            raise ValueError('Enter a valid email address')
        return value


class Registration(Credentials):
    name: str = Field(min_length=1, max_length=100)

    @field_validator('name')
    @classmethod
    def nonempty_name(cls, value):
        if not value.strip():
            raise ValueError('Enter your name')
        return value.strip()


def register_auth(app, database, root):
    @app.get('/register')
    @app.get('/login')
    def auth_page(request: Request):
        mode = 'register' if request.url.path == '/register' else 'login'
        return RedirectResponse('/dashboard?auth=' + mode + '#studio', status_code=303)

    @app.get('/api/auth/session')
    def session(request: Request):
        with database() as conn:
            user = session_user(conn, request.cookies.get('transcriptai_session'))
            _, token = ensure_guest(conn, request)
        response = JSONResponse({'user': user, 'guest': user is None})
        set_guest_cookie(response, request, token)
        return response

    @app.post('/api/auth/register', status_code=201)
    def register(value: Registration):
        encoded = password_hash(value.password)
        try:
            with database() as conn:
                conn.execute('INSERT INTO users(name,email,password_hash) VALUES(?,?,?)', (value.name, value.email, encoded))
        except sqlite3.IntegrityError:
            raise HTTPException(409, 'An account with this email already exists. Please sign in.')
        return {'message': 'Account created. Please sign in.'}

    @app.post('/api/auth/login')
    def login(value: Credentials, request: Request):
        with database() as conn:
            row = conn.execute('SELECT * FROM users WHERE email=?', (value.email,)).fetchone()
            encoded = password_hash(value.password, row['password_hash'].split(':')[0] if row else '00' * 16)
            if not row or not hmac.compare_digest(encoded, row['password_hash']):
                raise HTTPException(401, 'Email or password is incorrect.')
            token = secrets.token_urlsafe(32)
            old_token = request.cookies.get('transcriptai_session', '')
            conn.execute('DELETE FROM sessions WHERE token_hash=?', (hashlib.sha256(old_token.encode()).hexdigest(),))
            conn.execute('DELETE FROM sessions WHERE expires<=?', (time.time(),))
            conn.execute('INSERT INTO sessions VALUES(?,?,?)', (hashlib.sha256(token.encode()).hexdigest(), row['id'], time.time()+86400))
        response = JSONResponse({'message': 'Signed in', 'user': {'id': row['id'], 'name': row['name'], 'email': row['email']}})
        response.set_cookie('transcriptai_session', token, httponly=True, secure=is_https(request), samesite='lax', max_age=86400, path='/')
        return response

    @app.get('/api/auth/me')
    def me(request: Request):
        with database() as conn:
            user = session_user(conn, request.cookies.get('transcriptai_session'))
        if not user:
            raise HTTPException(401, 'Please sign in to continue.')
        return user

    @app.post('/api/auth/logout')
    def logout(request: Request):
        token = request.cookies.get('transcriptai_session', '')
        with database() as conn:
            conn.execute('DELETE FROM sessions WHERE token_hash=?', (hashlib.sha256(token.encode()).hexdigest(),))
            _, guest_token = ensure_guest(conn, request)
        response = JSONResponse({'message': 'Signed out'})
        response.delete_cookie('transcriptai_session', path='/')
        set_guest_cookie(response, request, guest_token)
        return response

    @app.post('/api/auth/transfer-guest')
    def transfer_guest(request: Request):
        with database() as conn:
            user = session_user(conn, request.cookies.get('transcriptai_session'))
            if not user:
                raise HTTPException(401, 'Please log in to transfer guest transcriptions.')
            guest = session_guest(conn, request.cookies.get('transcriptai_guest'))
            count = 0
            if guest:
                count = conn.execute('UPDATE transcripts SET user_id=?, guest_id=NULL WHERE guest_id=? AND user_id IS NULL',
                                     (user['id'], guest['id'])).rowcount
                conn.execute('DELETE FROM guest_sessions WHERE id=?', (guest['id'],))
        response = JSONResponse({'transferred': count})
        response.delete_cookie('transcriptai_guest', path='/')
        return response
