"""Where models live and how to fetch them. One cache folder, overridable for CI and the robot.

Fetching needs the internet once; after that every engine runs offline.
"""

import io
import os
from pathlib import Path
import shutil
import sys
import urllib.request
import zipfile

VOSK_URL = 'https://alphacephei.com/vosk/models/%s.zip'
PIPER_URL = ('https://huggingface.co/rhasspy/piper-voices/resolve/main/'
             '{family}/{code}/{name}/{quality}/{code}-{name}-{quality}{ext}')

# The baseline set: small enough for a 16 GB mini PC with no GPU, all offline.
VOSK_MODELS = {'en': 'vosk-model-small-en-in-0.4', 'hi': 'vosk-model-small-hi-0.22'}
PIPER_VOICES = {'en': 'en_US-lessac-medium', 'hi': 'hi_IN-pratham-medium'}
WHISPER_MODELS = ('base',)


def model_dir():
    return Path(os.environ.get('BHIDU_VOICE_MODELS', Path.home() / '.cache' / 'bhidu_voice'))


def vosk_path(name):
    return model_dir() / 'vosk' / name


def piper_path(voice):
    return model_dir() / 'piper' / (voice + '.onnx')


def whisper_root():
    return model_dir() / 'whisper'


def _get(url):
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read()


def fetch_vosk(name):
    dest = vosk_path(name)
    if dest.is_dir():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    print('fetching Vosk model', name, file=sys.stderr)
    with zipfile.ZipFile(io.BytesIO(_get(VOSK_URL % name))) as z:
        z.extractall(dest.parent)
    return dest


def fetch_piper(voice):
    dest = piper_path(voice)
    if dest.is_file() and dest.with_suffix('.onnx.json').is_file():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    code, name, quality = voice.split('-')
    for ext in ('.onnx', '.onnx.json'):
        url = PIPER_URL.format(family=code.split('_')[0], code=code, name=name,
                               quality=quality, ext=ext)
        print('fetching Piper voice file', url, file=sys.stderr)
        tmp = Path(str(dest.with_suffix(ext)) + '.part')
        tmp.write_bytes(_get(url))
        shutil.move(str(tmp), str(dest.with_suffix(ext)))
    return dest


def fetch_whisper(size):
    from faster_whisper import download_model
    root = whisper_root()
    root.mkdir(parents=True, exist_ok=True)
    print('fetching faster-whisper model', size, file=sys.stderr)
    return download_model(size, cache_dir=str(root))


def main(argv=None):
    """bhidu_voice_fetch: download the baseline models into the cache folder."""
    import argparse
    p = argparse.ArgumentParser(description=main.__doc__)
    p.add_argument('--vosk', nargs='*', default=list(VOSK_MODELS.values()))
    p.add_argument('--piper', nargs='*', default=list(PIPER_VOICES.values()))
    p.add_argument('--whisper', nargs='*', default=list(WHISPER_MODELS))
    a = p.parse_args(argv)
    for n in a.vosk:
        fetch_vosk(n)
    for v in a.piper:
        fetch_piper(v)
    for s in a.whisper:
        fetch_whisper(s)
    print('models are in', model_dir())


if __name__ == '__main__':
    main()
