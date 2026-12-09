import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
import app

@pytest.fixture
def clients(tmp_path, monkeypatch):
    monkeypatch.setattr(app, 'DB', tmp_path / 'auth.db')
    return TestClient(app.app), TestClient(app.app)

def signup(client, email):
    credentials = {'email': email, 'password': 'correct-password'}
    assert client.post('/api/auth/register', json={**credentials, 'name': 'Test User'}).status_code == 201
    assert client.get('/api/auth/me').status_code == 401
    response = client.post('/api/auth/login', json=credentials)
    assert response.status_code == 200
    assert 'HttpOnly' in response.headers['set-cookie']
    return credentials

def test_account_flow_and_private_records(clients):
    first, second = clients
    assert first.get('/dashboard').status_code == 200
    assert first.get('/').url.path == '/dashboard'
    assert first.get('/static/dashboard.html').status_code == 200
    assert first.get('/api/transcripts').json() == []
    credentials = signup(first, 'first@example.com')
    record = first.post('/api/transcripts', json={'title': 'Private', 'text': 'नमस्ते hello'}).json()
    signup(second, 'second@example.com')
    assert second.get('/api/transcripts').json() == []
    path = f"/api/transcripts/{record['id']}"
    for method in ('get', 'put', 'delete'):
        kwargs = {'json': {'title': 'Stolen'}} if method == 'put' else {}
        assert getattr(second, method)(path, **kwargs).status_code == 404
    assert second.post(path + '/audio/0', content=b'bad').status_code == 404
    with pytest.raises(WebSocketDisconnect):
        with second.websocket_connect(path + '/live'):
            pass
    assert first.get(path).json()['text'] == 'नमस्ते hello'
    cookie = first.cookies.get('transcriptai_session')
    assert first.post('/api/auth/logout').status_code == 200
    first.cookies.set('transcriptai_session', cookie)
    assert first.get('/api/transcripts').json() == []
    first.cookies.clear()
    assert first.post('/api/auth/login', json={**credentials, 'password': 'wrong-password'}).status_code == 401
    assert first.post('/api/auth/login', json=credentials).status_code == 200
    assert first.get(path).status_code == 200

def test_validation_origin_and_legacy_records(clients):
    first, _ = clients
    assert first.post('/api/auth/register', json={'name': ' ', 'email': 'bad', 'password': 'short'}).status_code == 422
    signup(first, 'owner@example.com')
    assert first.post('/api/auth/register', json={'name': 'Other', 'email': 'OWNER@example.com', 'password': 'other-password'}).status_code == 409
    assert first.post('/api/auth/logout', headers={'origin': 'https://foreign.example'}).status_code == 403
    with app.database() as conn:
        legacy = conn.execute("INSERT INTO transcripts(title,text) VALUES('Legacy','kept')").lastrowid
        encoded = conn.execute('SELECT password_hash FROM users').fetchone()[0]
        assert 'correct-password' not in encoded
    assert first.get(f'/api/transcripts/{legacy}').status_code == 404
    assert first.get('/api/transcripts').json() == []
    with app.database() as conn:
        assert conn.execute('SELECT text FROM transcripts WHERE id=?', (legacy,)).fetchone()[0] == 'kept'
