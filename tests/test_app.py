import io
import wave
import pytest
from fastapi.testclient import TestClient
import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(app, 'PROVIDER', 'whisper')
    monkeypatch.setattr(app, 'DB', tmp_path / 'test.db')
    monkeypatch.setattr(app, 'recognize', lambda audio, language: 'नमस्ते hello world')
    client = TestClient(app.app)
    client.post('/api/auth/register', json={'name': 'Test', 'email': 'test@example.com', 'password': 'test-password'})
    assert client.post('/api/auth/login', json={'email': 'test@example.com', 'password': 'test-password'}).status_code == 200
    return client


def audio():
    output = io.BytesIO()
    with wave.open(output, 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b'\x00\x00' * 16000)
    return output.getvalue()


def test_crud_and_unicode_search(client):
    created = client.post('/api/transcripts', json={'title': 'Meeting', 'text': 'नमस्ते'} )
    assert created.status_code == 201
    record_id = created.json()['id']
    assert client.get('/api/transcripts?q=नमस्ते').json()[0]['id'] == record_id
    assert client.put(f'/api/transcripts/{record_id}', json={'title': 'Edited', 'text': 'नमस्ते English'}).json()['text'] == 'नमस्ते English'
    assert client.get(f'/api/transcripts/{record_id}').json()['title'] == 'Edited'
    assert client.delete(f'/api/transcripts/{record_id}').status_code == 204
    assert client.get(f'/api/transcripts/{record_id}').status_code == 404
    assert client.get('/api/transcripts').json() == []


def test_audio_retry_is_idempotent_and_persistent(client):
    record_id = client.post('/api/transcripts', json={'title': 'Live'}).json()['id']
    path = f'/api/transcripts/{record_id}/audio/0'
    first = client.post(path, content=audio())
    assert first.status_code == 200
    assert first.json()['text'] == 'नमस्ते hello world'
    repeated = client.post(path, content=audio()).json()
    assert repeated == {key: value for key, value in first.json().items()
                        if key not in ('processing_seconds', 'audio_seconds')}
    assert client.get(f'/api/transcripts/{record_id}').json()['duration'] == 1
    assert client.post(f'/api/transcripts/{record_id}/audio/1', content=audio()).json()['duration'] == 2
    client.delete(f'/api/transcripts/{record_id}')
    with app.database() as conn:
        assert conn.execute('SELECT COUNT(*) FROM chunks').fetchone()[0] == 0


def test_invalid_audio_and_validation(client):
    assert client.post('/api/transcripts', json={'title': ''}).status_code == 422
    record_id = client.post('/api/transcripts', json={'title': 'Test'}).json()['id']
    assert client.post(f'/api/transcripts/{record_id}/audio/0', content=b'bad').status_code == 400
    assert client.post(f'/api/transcripts/{record_id}/audio/0', content=b'x'*500001).status_code == 413
    assert client.post(f'/api/transcripts/{record_id}/audio/-1', content=audio()).status_code == 400


def test_model_failure_does_not_commit_chunk(client, monkeypatch):
    record_id = client.post('/api/transcripts', json={'title': 'Test'}).json()['id']
    def fail(*args):
        raise RuntimeError('offline')
    monkeypatch.setattr(app, 'recognize', fail)
    assert client.post(f'/api/transcripts/{record_id}/audio/0', content=audio()).status_code == 503
    assert client.get(f'/api/transcripts/{record_id}').json()['duration'] == 0


def test_frontend_serves(client):
    response = client.get('/', follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == '/dashboard'
    assert 'id="studio"' in client.get('/').text
    assert client.get('/static/index.html', follow_redirects=False).headers['location'] == '/dashboard#studio'
    assert client.get('/static/recorder.js').status_code == 200
    assert '← Home' not in client.get('/dashboard').text
    for route in ('/dashboard', '/history'):
        response = client.get(route)
        assert response.status_code == 200
        assert 'id="records"' in response.text
        assert response.headers['cache-control'] == 'no-store'


def test_prepare_reports_failure_without_starting_session(client, monkeypatch):
    def fail():
        raise RuntimeError('missing model')
    monkeypatch.setattr(app, 'load_engine', fail)
    assert client.post('/api/model/prepare').status_code == 503
    assert client.get('/api/transcripts').json() == []


def test_mixed_language_and_decode_settings(monkeypatch):
    from types import SimpleNamespace
    captured = {}
    class Model:
        def transcribe(self, samples, **options):
            captured.update(options)
            assert samples.shape == (16000,)
            return iter([SimpleNamespace(text=' नमस्ते hello ')]), None
    monkeypatch.setattr(app, 'load_engine', lambda: Model())
    assert app.recognize(audio(), 'hi-en') == 'नमस्ते hello'
    assert captured['language'] is None
    assert captured['initial_prompt'] is None
    assert captured['temperature'] == 0.0
    assert captured['best_of'] == 1
    app.recognize(audio(), 'auto')
    assert captured['language'] is None
    assert captured['initial_prompt'] is None


def test_database_connections_close_after_transaction(client):
    import sqlite3
    with app.database() as conn:
        conn.execute("INSERT INTO transcripts(title) VALUES ('Connection test')")
    with pytest.raises(sqlite3.ProgrammingError, match='closed'):
        conn.execute('SELECT 1')
    with app.database() as fresh:
        assert fresh.execute("SELECT title FROM transcripts WHERE title='Connection test'").fetchone()
