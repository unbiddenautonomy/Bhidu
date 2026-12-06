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


def grammar_path(vosk_name):
    return model_dir() / 'grammar' / (vosk_name + '.txt')


def read_grammar(vosk_name):
    """Return the word list for a Vosk model, or None when there is none."""
    path = grammar_path(vosk_name)
    if not path.is_file():
        return None
    words = [w.strip() for w in path.read_text(encoding='utf-8').splitlines()]
    return [w for w in words if w] or None


def model_words(vosk_name):
    """Return the path of a Vosk model's own word list, if the model ships one."""
    for rel in ('graph/words.txt', 'words.txt'):
        p = vosk_path(vosk_name) / rel
        if p.is_file():
            return p
    return None


def write_grammars(names=None):
    """Write a word list per Vosk model from Bhidu's lexicon.

    Runs bhidu_executive's vocabulary tool as a command, so this package never imports the
    executive's code. With the model's own words.txt the list keeps only words the model can
    say, in its own script; without it, the whole lexicon (Vosk skips words it lacks).
    """
    import subprocess
    for name in names or VOSK_MODELS.values():
        cmd = [sys.executable, '-m', 'bhidu_executive.language.vocabulary']
        own = model_words(name)
        if own:
            cmd.append(str(own))
        out = subprocess.run(cmd, check=True, capture_output=True, text=True).stdout
        dest = grammar_path(name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(out, encoding='utf-8')
        note = '' if own else ' (the model has no words.txt)'
        print('wrote %d words to %s%s' % (len(out.split()), dest, note), file=sys.stderr)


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
    p.add_argument('--grammar', action='store_true',
                   help="write each Vosk model's word list from Bhidu's lexicon "
                        '(needs bhidu_executive importable)')
    a = p.parse_args(argv)
    for n in a.vosk:
        fetch_vosk(n)
    for v in a.piper:
        fetch_piper(v)
    for s in a.whisper:
        fetch_whisper(s)
    if a.grammar:
        write_grammars(a.vosk)
    print('models are in', model_dir())


if __name__ == '__main__':
    main()
