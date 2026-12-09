import hashlib
import time
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
import app

@pytest.fixture
def guests(tmp_path, monkeypatch):
    monkeypatch.setattr(app, 'DB', tmp_path / 'guest.db')
    first, second = TestClient(app.app), TestClient(app.app)
    for client in (first, second):
        response = client.get('/dashboard')
        assert response.status_code == 200
        assert 'HttpOnly' in response.headers['set-cookie']
        assert 'SameSite=lax' in response.headers['set-cookie']
        assert client.get('/api/auth/session').json() == {'user': None, 'guest': True}
    return first, second

def test_guest_crud_isolation_and_refresh(guests):
    first, second = guests
    created = first.post('/api/transcripts', json={'title':'Guest notes','text':'नमस्ते hello'}).json()
    path = f"/api/transcripts/{created['id']}"
    token = first.cookies.get('transcriptai_guest')
    first.get('/dashboard')
    assert first.cookies.get('transcriptai_guest') == token
    assert first.get('/api/transcripts?q=नमस्ते').json()[0]['id'] == created['id']
    assert second.get('/api/transcripts').json() == []
    for method in ('get','put','delete'):
        kwargs={'json':{'title':'Other'}} if method=='put' else {}
        assert getattr(second,method)(path,**kwargs).status_code == 404
    assert second.post(path+'/audio/0',content=b'bad').status_code == 404
    with pytest.raises(WebSocketDisconnect):
        with second.websocket_connect(path+'/live'):
            pass
    assert first.put(path,json={'title':'Edited','text':'Saved guest text'}).status_code == 200
    assert first.get(path).json()['text']=='Saved guest text'
    assert first.get('/api/auth/me').status_code==401
    assert first.delete(path).status_code==204
    assert first.get(path).status_code==404

def login(client):
    values={'name':'Guest account','email':'guest-account@example.com','password':'test-password'}
    assert client.post('/api/auth/register',json=values).status_code==201
    assert client.post('/api/auth/login',json=values).status_code==200

def test_logout_restores_guest_and_protects_accounts(guests):
    first, second=guests
    guest=first.post('/api/transcripts',json={'title':'Before login'}).json()
    login(first)
    assert first.get('/api/transcripts').json()==[]
    account=first.post('/api/transcripts',json={'title':'Account only'}).json()
    auth_cookie=first.cookies.get('transcriptai_session')
    assert first.post('/api/auth/logout').status_code==200
    assert first.get('/api/auth/me').status_code==401
    assert first.get(f"/api/transcripts/{account['id']}").status_code==404
    assert first.get(f"/api/transcripts/{guest['id']}").status_code==200
    second.cookies.set('transcriptai_session',auth_cookie)
    assert second.get('/api/auth/me').status_code==401
    assert second.get(f"/api/transcripts/{account['id']}").status_code==404

def test_transfer_is_explicit_and_revokes_old_guest_token(guests):
    first, second=guests
    record=first.post('/api/transcripts',json={'title':'Guest to transfer','text':'hello'}).json()
    old=first.cookies.get('transcriptai_guest')
    assert first.post('/api/auth/transfer-guest').status_code==401
    login(first)
    assert first.get(f"/api/transcripts/{record['id']}").status_code==404
    assert first.post('/api/auth/transfer-guest').json()['transferred']==1
    assert first.post('/api/auth/transfer-guest').json()['transferred']==0
    assert first.get(f"/api/transcripts/{record['id']}").json()['text']=='hello'
    second.cookies.clear();second.cookies.set('transcriptai_guest',old)
    assert second.get('/api/transcripts').status_code==401
    first.post('/api/auth/logout')
    assert first.get('/api/transcripts').json()==[]

def test_expired_or_forged_guest_does_not_claim_records(guests):
    first,_=guests
    record=first.post('/api/transcripts',json={'title':'Old guest'}).json()
    with app.database() as conn:
        conn.execute('UPDATE guest_sessions SET expires=?',(time.time()-1,))
    assert first.get('/api/transcripts').status_code==401
    first.get('/dashboard')
    assert first.get(f"/api/transcripts/{record['id']}").status_code==404
    with app.database() as conn:
        assert conn.execute('SELECT title FROM transcripts WHERE id=?',(record['id'],)).fetchone()[0]=='Old guest'
        assert all(row[0]!=first.cookies.get('transcriptai_guest') for row in conn.execute('SELECT token_hash FROM guest_sessions'))
    first.cookies.clear();first.cookies.set('transcriptai_guest','forged')
    assert first.get('/api/transcripts').status_code==401

def test_old_page_urls_and_guest_origin_checks(guests):
    first,_=guests
    for path, target in {'/':'/dashboard','/home':'/dashboard#studio','/history':'/dashboard#history','/profile':'/dashboard#profile','/login':'/dashboard?auth=login#studio','/register':'/dashboard?auth=register#studio','/static/auth.html':'/dashboard?auth=login#studio','/static/index.html':'/dashboard#studio'}.items():
        response=first.get(path,follow_redirects=False)
        assert response.status_code==303
        assert response.headers['location']==target
    assert first.post('/api/transcripts',json={'title':'Cross-origin'},headers={'origin':'https://other.example'}).status_code==403
    assert first.post('/api/auth/logout',headers={'origin':'https://other.example'}).status_code==403

def test_records_and_sessions_survive_a_new_process(guests):
    import os
    import sys
    import json
    import subprocess
    first, second = guests
    guest_record = first.post('/api/transcripts', json={'title':'Persistent guest','text':'नमस्ते English മലയാളം'}).json()
    guest_token = first.cookies.get('transcriptai_guest')
    login(second)
    user_record = second.post('/api/transcripts', json={'title':'Persistent account','text':'हिंदी and English'}).json()
    payload={'guest_token':guest_token,'user_token':second.cookies.get('transcriptai_session'), 'guest_record':guest_record,'user_record':user_record}
    script = '''
import json,sys
from fastapi.testclient import TestClient
import app
value=json.load(sys.stdin)
for kind,cookie in [('guest','transcriptai_guest'),('user','transcriptai_session')]:
 with TestClient(app.app) as client:
  client.cookies.set(cookie,value[kind+'_token'])
  record=value[kind+'_record']
  assert client.get('/api/transcripts/'+str(record['id'])).json()['text']==record['text']
  other=value['user_record' if kind=='guest' else 'guest_record']
  assert client.get('/api/transcripts/'+str(other['id'])).status_code==404
print('fresh-process persistence and isolation passed')
'''
    result = subprocess.run([sys.executable,'-c',script], input=json.dumps(payload), text=True, capture_output=True,
                            env={**os.environ,'DATABASE_PATH':str(app.DB.resolve())}, timeout=30)
    assert result.returncode == 0, result.stderr
    assert 'persistence and isolation passed' in result.stdout


def test_guest_schema_upgrade_preserves_legacy_rows(tmp_path, monkeypatch):
    import sqlite3
    target=tmp_path/'existing.db'
    monkeypatch.setattr(app,'DB',target)
    with sqlite3.connect(target) as conn:
        conn.execute('CREATE TABLE transcripts (id INTEGER PRIMARY KEY, title TEXT NOT NULL, text TEXT NOT NULL, language TEXT, duration REAL, created_at TEXT, updated_at TEXT, user_id INTEGER)')
        conn.execute("INSERT INTO transcripts VALUES(42,'Existing','नमस्ते മലയാളം', 'auto', 2.5, 'old-created', 'old-updated',7)")
        conn.execute('CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL)')
        conn.execute("INSERT INTO users VALUES(7,'Existing user','existing@example.com','unchanged-hash')")
    with app.database() as conn:
        record=dict(conn.execute('SELECT * FROM transcripts WHERE id=42').fetchone())
        assert record['user_id']==7 and record['guest_id'] is None
        assert record['text']=='नमस्ते മലയാളം' and record['duration']==2.5
        assert record['created_at']=='old-created' and record['updated_at']=='old-updated'
        assert conn.execute('SELECT password_hash FROM users WHERE id=7').fetchone()[0]=='unchanged-hash'
    with app.database() as conn:
        assert conn.execute('SELECT count(*) FROM transcripts').fetchone()[0]==1


def test_proxy_https_cookies_and_guest_transcript_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(app, 'DB', tmp_path / 'limits.db')
    monkeypatch.setenv('GUEST_MAX_TRANSCRIPTS', '2')
    http_client = TestClient(app.app)
    proxied_dash = http_client.get('/dashboard', headers={'x-forwarded-proto': 'https'})
    assert proxied_dash.status_code == 200
    assert 'Secure' in proxied_dash.headers['set-cookie']

    client = TestClient(app.app, base_url='https://testserver')
    assert client.get('/dashboard').status_code == 200
    assert client.post('/api/transcripts', json={'title': 'One'}).status_code == 201
    assert client.post('/api/transcripts', json={'title': 'Two'}).status_code == 201
    limited = client.post('/api/transcripts', json={'title': 'Three'})
    assert limited.status_code == 429
    login(client)
    login_res = client.post('/api/auth/login', json={'email':'guest-account@example.com','password':'test-password'})
    assert login_res.status_code == 200
    assert 'Secure' in login_res.headers['set-cookie']
    assert client.post('/api/transcripts', json={'title': 'Account entry'}).status_code == 201
