"""bhidu_voice_bench: score speech-to-text engines on the command corpus, offline.

Makes synthetic speech for every command with a text-to-speech engine (or uses your own
recordings in corpus/recorded/<id>.wav), runs each recogniser on it clean and with noise,
and writes a Markdown report and a JSON file of every result.

    bhidu_voice_bench --engines vosk whisper-base --out /tmp/voice_bench
"""

import argparse
import json
import os
from pathlib import Path
import re
import resource
import time
import zlib

import yaml

from .audio import read_wav, write_wav
from .engines import make_stt, make_tts
from .scoring import keyword_hits, word_errors

HERE = Path(__file__).resolve().parent


def default_corpus():
    for p in (HERE.parent / 'corpus' / 'commands.yaml',
              Path(os.environ.get('AMENT_PREFIX_PATH', '/nonexistent').split(':')[0])
              / 'share' / 'bhidu_voice' / 'corpus' / 'commands.yaml'):
        if p.is_file():
            return p
    try:
        from ament_index_python.packages import get_package_share_directory
        return Path(get_package_share_directory('bhidu_voice')) / 'corpus' / 'commands.yaml'
    except Exception:
        raise FileNotFoundError('cannot find corpus/commands.yaml; pass --corpus')


def load_corpus(path):
    return yaml.safe_load(Path(path).read_text())['commands']


def corpus_grammar(commands):
    """Every word of every command, in both scripts: the fixed word list for vosk-grammar."""
    out = set()
    for c in commands:
        for text in (c['say'], c.get('deva', '')):
            out.update(w for w in re.findall(r'[\wऀ-ॿ]+', text.lower()))
    return sorted(out)


def presets(commands):
    return {
        'vosk': ('vosk', {'grammar': False}),
        'vosk-corpus': ('vosk', {'grammar': corpus_grammar(commands)}),
        'vosk-lexicon': ('vosk', {}),  # the word lists from bhidu_voice_fetch --grammar
        'whisper-tiny': ('whisper', {'model': 'tiny'}),
        'whisper-base': ('whisper', {'model': 'base'}),
        'whisper-small': ('whisper', {'model': 'small'}),
    }


def synthesize(commands, tts, folder):
    folder.mkdir(parents=True, exist_ok=True)
    stats = []
    for c in commands:
        path = folder / (c['id'] + '.wav')
        if path.is_file():
            continue
        text, lang = (c['deva'], 'hi') if c.get('deva') else (c['say'], 'en')
        start = time.monotonic()
        audio = tts.synthesize(text, lang)
        stats.append((time.monotonic() - start, audio.seconds, lang))
        write_wav(path, audio)
    return stats


def run_engine(label, stt, commands, clips, snr):
    rows = []
    for c in commands:
        if c['id'] not in clips:
            continue
        audio = read_wav(clips[c['id']])
        if snr is not None:
            audio = audio.with_noise(snr, seed=zlib.crc32(c['id'].encode()) % 1000)
        start = time.monotonic()
        t = stt.transcribe(audio)
        secs = time.monotonic() - start
        errors, n = word_errors(c['say'], t.text)
        hits = keyword_hits(c['keys'], t.text)
        rows.append({'id': c['id'], 'lang': c['lang'], 'said': c['say'], 'heard': t.text,
                     'heard_lang': t.lang, 'confidence': round(t.confidence, 3),
                     'errors': errors, 'words': n, 'keys': len(c['keys']), 'key_hits': hits,
                     'seconds': round(secs, 3), 'audio_s': round(audio.seconds, 3)})
    return rows


def summarise(rows, lang=None):
    rows = [r for r in rows if lang is None or r['lang'] == lang]
    if not rows:
        return None
    words = sum(r['words'] for r in rows) or 1
    keys = sum(r['keys'] for r in rows) or 1
    return {
        'n': len(rows),
        'wer': sum(r['errors'] for r in rows) / words,
        'key_recall': sum(r['key_hits'] for r in rows) / keys,
        'all_keys': sum(r['key_hits'] == r['keys'] for r in rows) / len(rows),
        'latency': sum(r['seconds'] for r in rows) / len(rows),
        'rtf': sum(r['seconds'] for r in rows) / (sum(r['audio_s'] for r in rows) or 1),
    }


def report(results, tts_stats, meta):
    lines = ['# Speech-to-text baseline on the command corpus', '',
             meta, '',
             'WER counts near-identical words as right, after folding both sides to loose '
             "Roman spelling. Key recall is the share of each command's key words heard; "
             "'all keys' is the share of commands with every key word heard, the best guess "
             'at how often the parser would get the command. Latency is per command on this '
             'machine; RTF is processing time over audio time (below 1 is faster than real '
             'time).', '',
             '| Engine | Audio | Set | n | WER | Key recall | All keys | Latency s | RTF |',
             '|---|---|---|---|---|---|---|---|---|']
    for (engine, cond), rows in results.items():
        for lang in (None, 'en', 'hinglish'):
            s = summarise(rows, lang)
            if s:
                lines.append('| %s | %s | %s | %d | %.0f%% | %.0f%% | %.0f%% | %.2f | %.2f |' % (
                    engine, cond, lang or 'all', s['n'], 100 * s['wer'], 100 * s['key_recall'],
                    100 * s['all_keys'], s['latency'], s['rtf']))
    if tts_stats:
        lines += ['', '## Text to speech', '', '| Voice | Clips | Seconds of speech | RTF |',
                  '|---|---|---|---|']
        for lang in sorted({s[2] for s in tts_stats}):
            st = [s for s in tts_stats if s[2] == lang]
            lines.append('| %s | %d | %.1f | %.3f |' % (
                lang, len(st), sum(s[1] for s in st),
                sum(s[0] for s in st) / (sum(s[1] for s in st) or 1)))
    lines += ['', '## What each engine heard', '']
    for (engine, cond), rows in results.items():
        if cond != 'clean':
            continue
        lines += ['### %s' % engine, '', '| Said | Heard | Conf | Keys |', '|---|---|---|---|']
        for r in rows:
            lines.append('| %s | %s | %.2f | %d/%d |' % (
                r['said'], r['heard'].replace('|', '/') or '(nothing)', r['confidence'],
                r['key_hits'], r['keys']))
        lines.append('')
    return '\n'.join(lines) + '\n'


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('--corpus', default=None)
    p.add_argument('--recorded', default=None, help='folder of <id>.wav recordings')
    p.add_argument('--engines', nargs='+', default=['vosk', 'vosk-lexicon', 'whisper-base'])
    p.add_argument('--tts', default='piper')
    p.add_argument('--snr', type=float, nargs='*', default=[10.0],
                   help='also run with white noise at these signal-to-noise ratios (dB)')
    p.add_argument('--out', default='voice_bench')
    a = p.parse_args(argv)

    commands = load_corpus(a.corpus or default_corpus())
    out = Path(a.out)
    sets = {}
    tts_stats = []
    if a.recorded:
        sets['recorded'] = {f.stem: f for f in Path(a.recorded).glob('*.wav')}
    else:
        tts_stats = synthesize(commands, make_tts(a.tts), out / 'synthetic')
        sets['synthetic'] = {f.stem: f for f in (out / 'synthetic').glob('*.wav')}

    table = presets(commands)
    results = {}
    for name in a.engines:
        kind, options = table.get(name, (name, {}))
        start = time.monotonic()
        stt = make_stt(kind, options)
        load_s = time.monotonic() - start
        for set_name, clips in sets.items():
            for snr in [None] + list(a.snr):
                cond = set_name + (' + noise %g dB' % snr if snr is not None else '')
                key = (name, 'clean' if snr is None else cond)
                results[key] = run_engine(name, stt, commands, clips, snr)
                print('%-14s %-24s %s' % (name, cond, summarise(results[key])), flush=True)
        print('%s loaded in %.1f s' % (name, load_s))
        del stt

    peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    meta = '%d commands, %s speech from %s, CPU only, %d cores; peak memory %.0f MB.' % (
        len(commands), ' and '.join(sets), a.tts if not a.recorded else 'recordings',
        os.cpu_count() or 0, peak_mb)
    out.mkdir(parents=True, exist_ok=True)
    (out / 'report.md').write_text(report(results, tts_stats, meta))
    (out / 'results.json').write_text(json.dumps(
        {'%s | %s' % k: v for k, v in results.items()}, indent=1, ensure_ascii=False))
    print('wrote', out / 'report.md')
    return results


if __name__ == '__main__':
    main()
