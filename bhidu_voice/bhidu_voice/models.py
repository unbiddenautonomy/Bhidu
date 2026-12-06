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


def devanagari_words(paths):
    """Return every Devanagari word in some text files, for models with no words.txt."""
    import re
    words = set()
    for p in paths:
        p = Path(p)
        if p.is_file():
            words.update(re.findall(r'[\u0900-\u097f]+', p.read_text(encoding='utf-8')))
    return sorted(words)


def default_texts():
    """Return the command corpora in this source tree: this package's and the executive's."""
    here = Path(__file__).resolve().parent.parent
    return [here / 'corpus' / 'commands.yaml',
            here.parent / 'bhidu_executive' / 'test' / 'commands.yaml']


def write_grammars(names=None, texts=None):
    """Write a word list per Vosk model from Bhidu's lexicon.

    Runs bhidu_executive's vocabulary tool as a command, so this package never imports the
    executive's code. The tool keeps the words of a candidate list that Bhidu knows, in the
    candidate's own script. Candidates are the model's own words.txt when it ships one.
    The small Vosk models don't, so the candidates are then the lexicon itself (Roman, for
    the English model) plus every Devanagari word in the command corpora (for the Hindi
    model, whose vocabulary is Devanagari). Each model skips words it lacks.
    """
    import subprocess
    import tempfile
    tool = [sys.executable, '-m', 'bhidu_executive.language.vocabulary']

    def run(*args):
        out = subprocess.run(tool + list(args), check=True, capture_output=True,
                             text=True).stdout
        return [w for w in out.split('\n') if w.strip()]

    deva = devanagari_words(texts or default_texts())
    for name in names or VOSK_MODELS.values():
        own = model_words(name)
        if own:
            words = run(str(own))
        else:
            words = run()
            if deva:
                with tempfile.NamedTemporaryFile('w', suffix='.txt', encoding='utf-8') as f:
                    f.write(''.join('%s 0\n' % w for w in deva))
                    f.flush()
                    words += run(f.name)
        words = list(dict.fromkeys(words))
        dest = grammar_path(name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text('\n'.join(words) + '\n', encoding='utf-8')
        note = 'from its words.txt' if own else 'from the lexicon and corpus Devanagari'
        print('wrote %d words to %s, %s' % (len(words), dest, note), file=sys.stderr)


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
