"""Real public speech → running backend → Gemini → persisted Unicode.

No model response is mocked and no expected text is sent to the service.
Uses independent FLEURS recordings and a language-switch/pause-resume session.
"""
import asyncio
import json
import time
from pathlib import Path
import httpx
from websockets.asyncio.client import connect

ROOT = Path('data/speech-checks')


async def run_case(http, name, samples):
    response = await http.post('/api/transcripts', json={'title': 'Temporary real speech check: '+name})
    response.raise_for_status()
    record_id = response.json()['id']
    first_text = None
    stop_at = None
    events = []
    started = time.monotonic()
    try:
        async with connect(f'ws://127.0.0.1:8000/api/transcripts/{record_id}/live') as ws:
            assert json.loads(await ws.recv())['type'] == 'ready'
            async def send():
                nonlocal stop_at
                for index, sample in enumerate(samples):
                    if index:
                        await ws.send(json.dumps({'type':'pause'}))
                        await asyncio.sleep(2)
                        await ws.send(json.dumps({'type':'resume'}))
                    pcm = Path(sample['path']).read_bytes() + bytes(32000)
                    for offset in range(0,len(pcm),3200):
                        await ws.send(pcm[offset:offset+3200])
                        await asyncio.sleep(.1)
                stop_at = time.monotonic()-started
                await ws.send(json.dumps({'type':'stop'}))
            sender = asyncio.create_task(send())
            try:
                async with asyncio.timeout(sum(s['seconds'] for s in samples)+50):
                    async for raw in ws:
                        event = json.loads(raw)
                        kind = event['type']
                        if kind in ('interim','final') and first_text is None:
                            first_text = time.monotonic()-started
                        if kind in ('error','warning'):
                            events.append(event)
                        if kind == 'error':
                            raise RuntimeError(event['message'])
                        if kind == 'done':
                            break
            finally:
                sender.cancel()
                await asyncio.gather(sender,return_exceptions=True)
        saved = (await http.get(f'/api/transcripts/{record_id}')).json()
        result = {'case':name,'references':[s['reference'] for s in samples],
                  'transcript':saved['text'],'first_text_seconds':round(first_text,2) if first_text else None,
                  'stop_seconds':round(stop_at,2) if stop_at else None,
                  'text_before_stop':bool(first_text and stop_at and first_text<stop_at),'events':events}
        print(json.dumps(result,ensure_ascii=True),flush=True)
        return result
    finally:
        await http.delete(f'/api/transcripts/{record_id}')


async def main():
    samples = json.loads((ROOT/'sources.json').read_text(encoding='utf-8'))
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8000',trust_env=False,timeout=30) as http:
        (await http.get('/api/auth/session')).raise_for_status()
        results=[]
        for sample in samples:
            results.append(await run_case(http,sample['language'],[sample]))
            (ROOT/'results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
        results.append(await run_case(http,'language_switch_with_pause_resume',samples))
    (ROOT/'results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    assert all(r['transcript'] and r['text_before_stop'] for r in results), 'A live transcription check failed'


if __name__=='__main__':
    asyncio.run(main())
