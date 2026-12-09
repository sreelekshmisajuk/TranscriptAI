"""Backend-only Gemini Live connection. Never forward keys or raw provider errors."""
import asyncio
import base64
import json
import os
import logging
import time
from array import array
from urllib.parse import urlparse

from fastapi import WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
import httpx
from websockets.asyncio.client import connect
from auth import owner_column

ENDPOINT = 'wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent'
REPAIR_MODEL = os.getenv('GEMINI_REPAIR_MODEL', 'gemini-3.5-flash-lite')
REPAIR_PROMPT = (
    'Fix ONLY cross-script transliterations in multilingual speech-to-text output while preserving exact spoken words and meaning.\n'
    'Rules:\n'
    '1. Write every spoken word in the native script of its language:\n'
    '   - Spoken English words (including English loanwords or phrases written phonetically in Devanagari, Malayalam, or any other non-Latin script, such as मीटिंग -> meeting, इंटरव्यू -> interview, ഇന്റർവ്യൂ -> interview, ഹലോ -> Hello, ഐ ആം ഫ്രം കേരള -> I am from Kerala) MUST be written in English/Latin letters.\n'
    '   - Spoken Hindi words written in another script MUST be written in Devanagari (never Perso-Arabic/Urdu).\n'
    '   - Native words and local proper nouns must remain in their own native script.\n'
    '2. NEVER translate words between languages, rephrase, correct native spelling, summarize, or drop words. Keep exact word order and punctuation.\n'
    '3. Return ONLY the repaired text.'
)
log = logging.getLogger('uvicorn.error')


class ProviderFailure(Exception):
    """Only controlled, credential-free messages may be passed here."""


def safe_failure(error):
    if isinstance(error, ProviderFailure):
        return str(error)
    status = getattr(getattr(error, 'response', None), 'status_code', None)
    close = getattr(error, 'rcvd', None)
    reason = str(getattr(close, 'reason', '')).lower()
    if status == 429 or any(word in reason for word in ('quota', 'resource_exhausted', 'rate limit')):
        return 'Gemini quota or rate limit reached. Check the Google project quota and billing, then start a new recording.'
    if status in (401, 403) or any(word in reason for word in ('api key', 'permission', 'unauthenticated')):
        return 'Gemini rejected authentication or model access. Check the backend API key and project permissions.'
    if status == 404:
        return 'The configured Gemini model is unavailable for this API endpoint.'
    if isinstance(error, (TimeoutError, asyncio.TimeoutError)):
        return 'Gemini did not respond in time. Check your connection and start a new recording.'
    return 'The live connection was interrupted. Finalized text is saved. Check your network and start a new recording.'


def setup_message(model, language):
    return {'setup': {'model': 'models/' + model.removeprefix('models/'),
                      'generationConfig': {'responseModalities': ['TEXT']},
                      'inputAudioTranscription': {'mode': 'VERBATIM',
                                                 'languageCodes': []}}}


async def open_session(key, model, language):
    upstream = await connect(ENDPOINT, additional_headers={'x-goog-api-key': key},
                             open_timeout=15, max_size=2**20)
    try:
        await upstream.send(json.dumps(setup_message(model, language)))
        response = json.loads(await asyncio.wait_for(upstream.recv(), 20))
        if 'setupComplete' not in response:
            raise RuntimeError('Gemini did not accept session setup')
        return upstream
    except BaseException:
        await upstream.close()
        raise


async def restore_native_scripts(text, api_key, model=None):
    """Restore native scripts on code-switched segments without altering meaning or failing the stream."""
    repair_model = (model if model is not None else os.getenv('GEMINI_REPAIR_MODEL', REPAIR_MODEL)).strip()
    if not text or not text.strip() or text.isascii() or not repair_model or not api_key:
        return text
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{repair_model.removeprefix('models/')}:generateContent"
    body = {
        'systemInstruction': {'parts': [{'text': REPAIR_PROMPT}]},
        'contents': [{'parts': [{'text': text}]}],
        'generationConfig': {'temperature': 0, 'thinkingConfig': {'thinkingLevel': 'MINIMAL'}},
    }
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.post(url, headers={'x-goog-api-key': api_key}, json=body)
        if response.status_code != 200:
            return text
        repaired = response.json().get('candidates', [{}])[0].get('content', {}).get('parts', [{}])[0].get('text', '').strip()
        if not repaired or len(repaired) > max(len(text) * 2 + 40, 200):
            return text
        return repaired
    except Exception:
        return text


def _guest_quota_exceeded(conn, guest_id, daily_limit):
    if daily_limit <= 0:
        return False
    row = conn.execute('SELECT audio_seconds, window_started FROM guest_usage WHERE guest_id=?', (guest_id,)).fetchone()
    return bool(row and time.time() - row['window_started'] < 86400 and row['audio_seconds'] >= daily_limit)


def _record_guest_audio(conn, guest_id, audio_seconds):
    if not audio_seconds:
        return
    now = time.time()
    row = conn.execute('SELECT audio_seconds, window_started FROM guest_usage WHERE guest_id=?', (guest_id,)).fetchone()
    if not row or now - row['window_started'] >= 86400:
        conn.execute('INSERT OR REPLACE INTO guest_usage(guest_id, audio_seconds, window_started) VALUES(?,?,?)',
                     (guest_id, audio_seconds, now))
    else:
        conn.execute('UPDATE guest_usage SET audio_seconds=audio_seconds+? WHERE guest_id=?', (audio_seconds, guest_id))


def register_live_routes(app, database, get_record, provider, model, session_owner):
    active = {}
    active_guests = {}

    @app.websocket('/api/transcripts/{record_id}/live')
    async def live(browser: WebSocket, record_id: int):
        origin = browser.headers.get('origin')
        if origin and urlparse(origin).netloc != browser.headers.get('host'):
            await browser.close(code=1008)
            return
        def authorize_owner():
            with database() as conn:
                user = session_owner(conn, browser.cookies)
                if not user or not conn.execute(f'SELECT 1 FROM transcripts WHERE id=? AND {owner_column(user)}=?', (record_id, user['id'])).fetchone():
                    return None
                return user
        owner = await run_in_threadpool(authorize_owner)
        if not owner:
            await browser.close(code=1008)
            return
        await browser.accept()
        if provider() != 'gemini' or not os.getenv('GEMINI_API_KEY'):
            await browser.send_json({'type': 'error', 'message': 'Gemini is not configured. Check the backend .env file.'})
            await browser.close(code=1008)
            return
        is_guest = bool(owner.get('guest'))
        guest_id = owner['id'] if is_guest else None
        max_guest_seconds = int(os.getenv('GUEST_MAX_LIVE_SECONDS', '180'))
        daily_guest_seconds = int(os.getenv('GUEST_DAILY_AUDIO_SECONDS', '900'))
        if is_guest:
            if guest_id in active_guests:
                await browser.send_json({'type': 'error', 'message': 'Only one live recording is allowed at a time for a guest session.'})
                await browser.close(code=1008)
                return
            def check_quota():
                with database() as conn:
                    return _guest_quota_exceeded(conn, guest_id, daily_guest_seconds)
            if await run_in_threadpool(check_quota):
                await browser.send_json({'type': 'error', 'message': 'Guest daily live transcription limit reached. Create an account or sign in to continue.'})
                await browser.close(code=1008)
                return
        if record_id in active:
            await browser.close(code=1008)
            return
        token = object()
        active[record_id] = token
        if is_guest:
            active_guests[guest_id] = token
        upstream = None
        tasks = []
        total_bytes = 0
        frames = 0
        last_speech_frame = 0
        peak = 0
        rms_peak = 0
        audible_frames = 0
        finals = 0
        interims = 0
        timed_out = False
        raw_rms_peak = None
        ac_rms_peak = None
        guest_limit_hit = False
        revision = 0
        first_audio_at = None
        first_text_at = None
        last_update_at = None
        pending_text = asyncio.Queue()
        stopped = asyncio.Event()
        final_turn = asyncio.Event()
        completed_frames = -1
        try:
            def read_record():
                with database() as conn:
                    return get_record(conn, record_id)
            record = await run_in_threadpool(read_record)
            upstream = await open_session(os.environ['GEMINI_API_KEY'], model, record['language'])
            log.info('live session=%s initialized model=%s language=auto pcm=16000Hz/mono/int16', record_id, model)
            await browser.send_json({'type': 'ready'})

            def persist_final(text):
                with database() as conn:
                    get_record(conn, record_id)
                    conn.execute("UPDATE transcripts SET text=trim(text || ' ' || ?), updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?", (text, record_id))
                    return get_record(conn, record_id)

            async def persist_finals():
                api_key = os.environ.get('GEMINI_API_KEY', '')
                while True:
                    text = await pending_text.get()
                    try:
                        if text is None:
                            return
                        repaired = await restore_native_scripts(text, api_key)
                        updated = await run_in_threadpool(persist_final, repaired)
                        if pending_text.empty():
                            record['text'] = updated['text']
                            if repaired != text and not stopped.is_set():
                                await forward_text('final', record=dict(updated), persisted=True)
                    finally:
                        pending_text.task_done()

            async def forward_text(kind, **payload):
                nonlocal revision, first_text_at, last_update_at
                now = time.monotonic()
                first_text_at = first_text_at or now
                revision += 1
                # No transcript contents or credentials are logged.
                timing = {'first_text_ms': round((first_text_at-first_audio_at)*1000) if first_audio_at else None,
                          'update_gap_ms': round((now-last_update_at)*1000) if last_update_at else None}
                last_update_at = now
                await browser.send_json({'type': kind, 'revision': revision, 'timing': timing, **payload})

            async def finalize_upstream():
                nonlocal timed_out
                already_complete = final_turn.is_set() and last_speech_frame <= completed_frames
                if not already_complete:
                    final_turn.clear()
                    if audible_frames > 0 or interims > 0:
                        # Give Gemini VAD a brief trailing silence cushion before closing
                        # without inflating recorded duration metrics.
                        await upstream.send(json.dumps({'realtimeInput': {'audio': {
                            'mimeType': 'audio/pcm;rate=16000',
                            'data': base64.b64encode(bytes(12800)).decode('ascii')}}}))
                await upstream.send(json.dumps({'realtimeInput': {'audioStreamEnd': True}}))
                try:
                    if not already_complete:
                        wait_seconds = 5 if (audible_frames == 0 and interims == 0) else 15
                        await asyncio.wait_for(final_turn.wait(), wait_seconds)
                except asyncio.TimeoutError:
                    timed_out = True

            async def send_audio():
                nonlocal total_bytes, frames, peak, first_audio_at, last_speech_frame, rms_peak, audible_frames, raw_rms_peak, ac_rms_peak, guest_limit_hit
                while True:
                    event = await browser.receive()
                    if event['type'] == 'websocket.disconnect':
                        raise WebSocketDisconnect()
                    if not await run_in_threadpool(authorize_owner):
                        raise ProviderFailure('This session has ended. Refresh the dashboard before recording again.')
                    audio = event.get('bytes')
                    if audio is not None:
                        if not audio or len(audio) > 32000 or len(audio) % 2:
                            raise ValueError('Invalid PCM frame')
                        total_bytes += len(audio)
                        first_audio_at = first_audio_at or time.monotonic()
                        frames += 1
                        samples = array('h', audio)
                        peak = max(peak, max(abs(value) for value in samples) / 32768)
                        rms = (sum(value * value for value in samples) / len(samples)) ** 0.5 / 32768
                        rms_peak = max(rms_peak, rms)
                        if rms > 0.003:
                            last_speech_frame = frames
                            audible_frames += 1
                        await upstream.send(json.dumps({'realtimeInput': {'audio': {
                            'mimeType': 'audio/pcm;rate=16000',
                            'data': base64.b64encode(audio).decode('ascii')}}}))
                        if is_guest and max_guest_seconds > 0 and total_bytes / 32000 >= max_guest_seconds:
                            guest_limit_hit = True
                            stopped.set()
                            await finalize_upstream()
                            return
                        if frames % 20 == 0:
                            log.info('live session=%s forwarded_frames=%s seconds=%.1f peak=%.4f rms_peak=%.4f audible_frames=%s', record_id, frames, total_bytes / 32000, peak, rms_peak, audible_frames)
                            await browser.send_json({'type': 'audio_status', 'seconds': round(total_bytes / 32000, 1), 'peak': round(peak, 4)})
                        continue
                    payload = json.loads(event.get('text') or '{}')
                    msg_type = payload.get('type')
                    if msg_type == 'pause':
                        await upstream.send(json.dumps({'realtimeInput': {'audioStreamEnd': True}}))
                        log.info('live session=%s paused', record_id)
                    elif msg_type == 'resume':
                        log.info('live session=%s resumed', record_id)
                    elif msg_type == 'stop':
                        stopped.set()
                        raw_rms_peak = payload.get('raw_rms_peak')
                        ac_rms_peak = payload.get('ac_rms_peak')
                        await finalize_upstream()
                        return

            async def receive_text():
                nonlocal finals, interims, completed_frames
                async for raw in upstream:
                    event = json.loads(raw)
                    if 'error' in event:
                        code = event['error'].get('code')
                        if code == 429:
                            raise ProviderFailure('Gemini quota exhausted. Check your Google project quota and billing.')
                        raise ProviderFailure('Gemini returned a service error. Finalized text is saved; start a new recording.')
                    if 'goAway' in event:
                        await browser.send_json({'type': 'warning', 'message': 'Gemini says this session will expire soon. Stop and start a new recording to continue.'})
                    content = event.get('serverContent', {})
                    interim = content.get('interimInputTranscription')
                    if interim is not None:
                        interims += 1
                        final_turn.clear()
                        text = interim.get('text', '')
                        log.info('live session=%s interim characters=%s', record_id, len(text))
                        await forward_text('interim', text=text)
                    final = content.get('inputTranscription', {}).get('text')
                    if final:
                        finals += 1
                        log.info('live session=%s final segment=%s characters=%s', record_id, finals, len(final))
                        record['text'] = (record['text'] + ' ' + final).strip()
                        pending_text.put_nowait(final)
                        # Display the authoritative segment immediately; disk writes are
                        # ordered on a separate worker and confirmed by the done record.
                        await forward_text('final', record=dict(record), persisted=False)
                    if content.get('turnComplete') or content.get('generationComplete'):
                        completed_frames = frames
                        final_turn.set()
                if not final_turn.is_set():
                    raise RuntimeError('Provider connection ended before finalization')

            writer = asyncio.create_task(persist_finals())
            tasks = [asyncio.create_task(send_audio()), asyncio.create_task(receive_text()), writer]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
            for task in tasks:
                if task is not writer and not task.done():
                    task.cancel()
            await asyncio.gather(*tasks[:2], return_exceptions=True)
            pending_text.put_nowait(None)
            await writer
            def save_duration():
                seconds = total_bytes / 32000
                with database() as conn:
                    conn.execute('UPDATE transcripts SET duration=duration+? WHERE id=?', (seconds, record_id))
                    if is_guest:
                        _record_guest_audio(conn, guest_id, seconds)
                    return get_record(conn, record_id)
            saved = await run_in_threadpool(save_duration)
            total_bytes = 0
            if guest_limit_hit:
                await browser.send_json({'type': 'warning', 'message': 'Guest recording duration limit reached. Finalized text is saved; create an account for longer sessions.'})
            elif not finals:
                quiet_input = (
                    rms_peak < .003
                    or (raw_rms_peak is not None and raw_rms_peak < .0005)
                    or (ac_rms_peak is not None and ac_rms_peak < .0005)
                    or (interims == 0 and ac_rms_peak is not None and ac_rms_peak < .003)
                )
                if quiet_input:
                    warning_message = 'The selected microphone sent silence or only low background noise. Check that your microphone is unmuted in Windows Sound Settings, speak closer, or choose another microphone.'
                elif timed_out:
                    warning_message = 'The service timed out waiting for final speech recognition. Try speaking closer or switching microphones; if live words appeared, they remain as an unsaved preview.'
                else:
                    warning_message = 'The service received audio but returned no recognized speech. Try another microphone input. If live words appeared, they remain as an unsaved preview.'
                await browser.send_json({'type': 'warning', 'message': warning_message})
            elif timed_out:
                await browser.send_json({'type': 'warning', 'message': 'Finalization timed out. Saved text is retained; the final phrase may be incomplete.'})
            if active.get(record_id) is token:
                active.pop(record_id)
            if is_guest and active_guests.get(guest_id) is token:
                active_guests.pop(guest_id)
            await browser.send_json({'type': 'done', 'record': saved})
        except WebSocketDisconnect:
            pass
        except Exception as error:
            # Exceptions may contain authenticated URLs or provider details.
            # Return a controlled message and never log credentials.
            try:
                log.warning('live session=%s error_type=%s', record_id, type(error).__name__)
                await browser.send_json({'type': 'error', 'message': safe_failure(error)})
            except Exception:
                pass
        finally:
            # Even on disconnect, drain finalized segments before closing the worker.
            for task in tasks[:2]:
                task.cancel()
            await asyncio.gather(*tasks[:2], return_exceptions=True)
            if len(tasks) == 3:
                if not tasks[2].done():
                    pending_text.put_nowait(None)
                await asyncio.gather(tasks[2], return_exceptions=True)
            if total_bytes:
                def save_remaining_duration():
                    seconds = total_bytes / 32000
                    with database() as conn:
                        conn.execute('UPDATE transcripts SET duration=duration+? WHERE id=?', (seconds, record_id))
                        if is_guest:
                            _record_guest_audio(conn, guest_id, seconds)
                await run_in_threadpool(save_remaining_duration)
            if upstream is not None:
                await upstream.close()
            if active.get(record_id) is token:
                active.pop(record_id)
            if is_guest and active_guests.get(guest_id) is token:
                active_guests.pop(guest_id)
            log.info('live session=%s closed frames=%s finals=%s interims=%s peak=%.4f rms_peak=%.4f raw_rms_peak=%s ac_rms_peak=%s audible_frames=%s timed_out=%s', record_id, frames, finals, interims, peak, rms_peak, raw_rms_peak, ac_rms_peak, audible_frames, timed_out)
            try:
                await browser.close()
            except Exception:
                pass
