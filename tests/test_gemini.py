import asyncio
import json
import pytest
from fastapi.testclient import TestClient
import app
import gemini_live


@pytest.fixture(params=['account', 'guest'])
def client(tmp_path, monkeypatch, request):
    monkeypatch.setattr(app, 'DB', tmp_path / 'live.db')
    monkeypatch.setattr(app, 'PROVIDER', 'gemini')
    monkeypatch.setenv('GEMINI_API_KEY', 'test-secret')
    async def passthrough(text, api_key, model=None):
        return text
    monkeypatch.setattr(gemini_live, 'restore_native_scripts', passthrough)
    client = TestClient(app.app)
    if request.param == 'guest':
        assert client.get('/dashboard').status_code == 200
    else:
        client.post('/api/auth/register', json={'name': 'Test', 'email': 'test@example.com', 'password': 'test-password'})
        assert client.post('/api/auth/login', json={'email': 'test@example.com', 'password': 'test-password'}).status_code == 200
    return client


def test_config_hints_and_no_key():
    setup = gemini_live.setup_message('gemini-3.5-transcribe-live', 'hi-en')
    assert setup['setup']['inputAudioTranscription']['languageCodes'] == []
    assert setup['setup']['inputAudioTranscription']['mode'] == 'VERBATIM'
    assert 'key' not in json.dumps(setup).lower()


def test_key_never_in_health_or_static_files(client):
    assert 'test-secret' not in client.get('/api/health').text
    assert client.get('/.env').status_code == 404
    assert client.get('/static/../.env').status_code == 404
    assert client.get('/api/health').json()['provider'] == 'gemini'


def test_stream_saves_finals_not_interim(client, monkeypatch):
    sent = []
    class Upstream:
        def __init__(self):
            self.events = asyncio.Queue()
        async def send(self, raw):
            event = json.loads(raw)
            sent.append(event)
            if event['realtimeInput'].get('audioStreamEnd'):
                await self.events.put({'serverContent': {'interimInputTranscription': {'text': 'not final'}}})
                await self.events.put({'serverContent': {'inputTranscription': {'text': 'नमस्ते hello'}}})
                await self.events.put({'serverContent': {'generationComplete': True}})
        def __aiter__(self):
            return self
        async def __anext__(self):
            return json.dumps(await self.events.get())
        async def close(self):
            pass
    async def fake_open(*args):
        return Upstream()
    monkeypatch.setattr(gemini_live, 'open_session', fake_open)
    record_id = client.post('/api/transcripts', json={'title': 'Live test', 'language': 'hi-en'}).json()['id']
    with client.websocket_connect(f'/api/transcripts/{record_id}/live') as ws:
        assert ws.receive_json()['type'] == 'ready'
        ws.send_bytes(bytes(3200))
        ws.send_json({'type': 'stop'})
        assert ws.receive_json()['type'] == 'interim'
        assert ws.receive_json()['record']['text'] == 'नमस्ते hello'
        assert ws.receive_json()['type'] == 'done'
    record = client.get(f'/api/transcripts/{record_id}').json()
    assert record['text'] == 'नमस्ते hello'
    assert record['duration'] == pytest.approx(.1)
    assert sent[0]['realtimeInput']['audio']['mimeType'] == 'audio/pcm;rate=16000'


def test_failure_is_sanitized(client, monkeypatch):
    async def fail(*args):
        raise RuntimeError('test-secret must never be returned')
    monkeypatch.setattr(gemini_live, 'open_session', fail)
    record_id = client.post('/api/transcripts', json={'title': 'Test'}).json()['id']
    with client.websocket_connect(f'/api/transcripts/{record_id}/live') as ws:
        response = ws.receive_json()
        assert response['type'] == 'error'
        assert 'test-secret' not in json.dumps(response)


def test_cross_origin_connection_rejected(client):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect('/api/transcripts/1/live', headers={'origin': 'https://untrusted.example'}):
            pass

def test_stream_session_revocation(client, monkeypatch):
    class Upstream:
        async def send(self, raw):
            raise AssertionError('Revoked session audio must not reach Gemini')
        def __aiter__(self):
            return self
        async def __anext__(self):
            await asyncio.Future()
        async def close(self):
            pass
    async def fake_open(*args):
        return Upstream()
    monkeypatch.setattr(gemini_live,'open_session',fake_open)
    record=client.post('/api/transcripts',json={'title':'Revocation test'}).json()
    with client.websocket_connect(f"/api/transcripts/{record['id']}/live") as ws:
        assert ws.receive_json()['type']=='ready'
        with app.database() as conn:
            conn.execute('DELETE FROM sessions')
            conn.execute('UPDATE guest_sessions SET expires=0')
        ws.send_bytes(bytes(3200))
        event=ws.receive_json()
        assert event['type']=='error'
        assert 'session has ended' in event['message']


def test_audible_stop_sends_trailing_silence_and_dc_only_warns_quiet_mic(client, monkeypatch):
    from array import array
    sent = []
    class Upstream:
        def __init__(self):
            self.events = asyncio.Queue()
        async def send(self, raw):
            event = json.loads(raw)
            sent.append(event)
            if event['realtimeInput'].get('audioStreamEnd'):
                await self.events.put({'serverContent': {'generationComplete': True}})
        def __aiter__(self):
            return self
        async def __anext__(self):
            return json.dumps(await self.events.get())
        async def close(self):
            pass
    async def fake_open(*args):
        return Upstream()
    monkeypatch.setattr(gemini_live, 'open_session', fake_open)
    record_id = client.post('/api/transcripts', json={'title': 'DC test'}).json()['id']
    loud_dc = array('h', [500] * 1600).tobytes()
    with client.websocket_connect(f'/api/transcripts/{record_id}/live') as ws:
        assert ws.receive_json()['type'] == 'ready'
        ws.send_bytes(loud_dc)
        ws.send_json({'type': 'stop', 'raw_rms_peak': 0.015, 'ac_rms_peak': 0.0})
        warning = ws.receive_json()
        assert warning['type'] == 'warning'
        assert 'silence or only low background noise' in warning['message']
        done = ws.receive_json()
        assert done['type'] == 'done'
        assert done['record']['duration'] == pytest.approx(.1)
    assert any(
        ev['realtimeInput'].get('audio', {}).get('data') and len(ev['realtimeInput']['audio']['data']) > 10000
        for ev in sent
    )


def test_restore_native_scripts_repairs_and_falls_back(monkeypatch):
    import httpx
    async def run():
        # Pure ASCII skips API call.
        assert await gemini_live.restore_native_scripts('Hello world', 'k') == 'Hello world'

        class FakeResponse:
            status_code = 200
            def json(self):
                return {'candidates': [{'content': {'parts': [{'text': 'ഇന്ന് എനിക്ക് ഒരു interview ഉണ്ട്.'}]}}]}

        class FakeClient:
            def __init__(self, **kwargs):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *args):
                pass
            async def post(self, url, headers=None, json=None):
                assert 'test-secret' not in url
                assert headers['x-goog-api-key'] == 'k'
                return FakeResponse()

        monkeypatch.setattr(httpx, 'AsyncClient', FakeClient)
        assert await gemini_live.restore_native_scripts('ഇന്ന് എനിക്ക് ഒരു ഇന്റർവ്യൂ ഉണ്ട്.', 'k') == 'ഇന്ന് എനിക്ക് ഒരു interview ഉണ്ട്.'

        class FailingClient(FakeClient):
            async def post(self, url, headers=None, json=None):
                raise RuntimeError('network error')

        monkeypatch.setattr(httpx, 'AsyncClient', FailingClient)
        assert await gemini_live.restore_native_scripts('ഇന്ന് നല്ല ദിവസമാണ്.', 'k') == 'ഇന്ന് നല്ല ദിവസമാണ്.'

    asyncio.run(run())


def test_guest_live_duration_and_daily_quota(tmp_path, monkeypatch):
    monkeypatch.setattr(app, 'DB', tmp_path / 'guest_quota.db')
    monkeypatch.setattr(app, 'PROVIDER', 'gemini')
    monkeypatch.setenv('GEMINI_API_KEY', 'test-secret')
    monkeypatch.setenv('GUEST_MAX_LIVE_SECONDS', '1')
    monkeypatch.setenv('GUEST_DAILY_AUDIO_SECONDS', '1')
    async def passthrough(text, api_key, model=None):
        return text
    monkeypatch.setattr(gemini_live, 'restore_native_scripts', passthrough)

    class Upstream:
        def __init__(self):
            self.events = asyncio.Queue()
        async def send(self, raw):
            event = json.loads(raw)
            if event['realtimeInput'].get('audioStreamEnd'):
                await self.events.put({'serverContent': {'inputTranscription': {'text': 'hello'}, 'generationComplete': True}})
        def __aiter__(self):
            return self
        async def __anext__(self):
            return json.dumps(await self.events.get())
        async def close(self):
            pass

    async def fake_open(*args):
        return Upstream()
    monkeypatch.setattr(gemini_live, 'open_session', fake_open)

    client = TestClient(app.app)
    assert client.get('/dashboard').status_code == 200
    first_id = client.post('/api/transcripts', json={'title': 'Quota 1'}).json()['id']
    with client.websocket_connect(f'/api/transcripts/{first_id}/live') as ws:
        assert ws.receive_json()['type'] == 'ready'
        ws.send_bytes(bytes(32000))
        final_ev = ws.receive_json()
        assert final_ev['type'] == 'final'
        warn_ev = ws.receive_json()
        assert warn_ev['type'] == 'warning'
        assert 'duration limit' in warn_ev['message']
        done_ev = ws.receive_json()
        assert done_ev['type'] == 'done'
        assert done_ev['record']['text'] == 'hello'

    second_id = client.post('/api/transcripts', json={'title': 'Quota 2'}).json()['id']
    with client.websocket_connect(f'/api/transcripts/{second_id}/live') as ws:
        err_ev = ws.receive_json()
        assert err_ev['type'] == 'error'
        assert 'daily live transcription limit' in err_ev['message']


def test_repaired_final_persists_and_quiet_interim_sends_trailing_silence(tmp_path, monkeypatch):
    monkeypatch.setattr(app, 'DB', tmp_path / 'repair_live.db')
    monkeypatch.setattr(app, 'PROVIDER', 'gemini')
    monkeypatch.setenv('GEMINI_API_KEY', 'test-secret')

    async def fake_repair(text, api_key, model=None):
        return text.replace('ഇന്റർവ്യൂ', 'interview')

    monkeypatch.setattr(gemini_live, 'restore_native_scripts', fake_repair)
    sent = []

    class Upstream:
        def __init__(self):
            self.events = asyncio.Queue()
        async def send(self, raw):
            event = json.loads(raw)
            sent.append(event)
            if event['realtimeInput'].get('audio', {}).get('data') and len(sent) == 1:
                await self.events.put({'serverContent': {'interimInputTranscription': {'text': 'ഇന്ന്'}}})
            if event['realtimeInput'].get('audioStreamEnd'):
                await self.events.put({'serverContent': {'inputTranscription': {'text': 'ഇന്ന് എനിക്ക് ഒരു ഇന്റർവ്യൂ ഉണ്ട്.'}, 'generationComplete': True}})
        def __aiter__(self):
            return self
        async def __anext__(self):
            return json.dumps(await self.events.get())
        async def close(self):
            pass

    async def fake_open(*args):
        return Upstream()
    monkeypatch.setattr(gemini_live, 'open_session', fake_open)

    client = TestClient(app.app)
    assert client.get('/dashboard').status_code == 200
    record_id = client.post('/api/transcripts', json={'title': 'Repair live'}).json()['id']
    with client.websocket_connect(f'/api/transcripts/{record_id}/live') as ws:
        assert ws.receive_json()['type'] == 'ready'
        ws.send_bytes(bytes(3200))
        assert ws.receive_json()['type'] == 'interim'
        ws.send_json({'type': 'stop'})
        assert ws.receive_json()['type'] == 'final'
        done_ev = ws.receive_json()
        assert done_ev['type'] == 'done'
        assert done_ev['record']['text'] == 'ഇന്ന് എനിക്ക് ഒരു interview ഉണ്ട്.'
    assert any(
        ev['realtimeInput'].get('audio', {}).get('data') and len(ev['realtimeInput']['audio']['data']) > 10000
        for ev in sent
    )
