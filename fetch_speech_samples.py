"""Fetch three public human recordings for development, never application input."""
import io
import json
import tarfile
from pathlib import Path
import requests
import av

ROOT = Path('data/speech-checks')
ROOT.mkdir(parents=True, exist_ok=True)
records = []
for language in ('en_us', 'hi_in', 'ml_in'):
    base = f'https://huggingface.co/datasets/google/fleurs/resolve/main/data/{language}'
    metadata = requests.get(base + '/dev.tsv', timeout=40)
    metadata.raise_for_status()
    rows = [line.split('\t') for line in metadata.text.splitlines()]
    # Read only the first WAV from the streaming archive, not the entire dataset.
    with requests.get(base + '/audio/dev.tar.gz', stream=True, timeout=60) as response:
        response.raise_for_status()
        with tarfile.open(fileobj=response.raw, mode='r|gz') as archive:
            for member in archive:
                if member.isfile() and member.name.endswith('.wav'):
                    data = archive.extractfile(member).read()
                    filename = Path(member.name).name
                    break
    row = next(row for row in rows if len(row)>2 and row[1] == filename)
    resampler = av.AudioResampler(format='s16', layout='mono', rate=16000)
    chunks = []
    with av.open(io.BytesIO(data)) as audio:
        for frame in audio.decode(audio=0):
            for output in resampler.resample(frame):
                chunks.append(output.to_ndarray().tobytes())
        for output in resampler.resample(None):
            chunks.append(output.to_ndarray().tobytes())
    pcm = b''.join(chunks)
    path = ROOT / f'{language}.pcm'
    path.write_bytes(pcm)
    records.append({'language': language, 'path': str(path), 'filename': filename,
                    'reference': row[2], 'seconds': len(pcm)/32000,
                    'source': base + '/audio/dev.tar.gz'})
    print(language, 'seconds:', round(len(pcm)/32000, 1), flush=True)
(ROOT / 'sources.json').write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
