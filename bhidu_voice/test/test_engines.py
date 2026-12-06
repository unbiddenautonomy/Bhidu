"""The real engines on synthetic speech.

Each test skips when its engine or model is missing, so these run in the voice workflow
(which fetches the models) and skip in the ROS build.
"""

import importlib.util

from bhidu_voice import models
from bhidu_voice.audio import Audio, STT_RATE
from bhidu_voice.engines import make_stt, make_tts
from bhidu_voice.scoring import keyword_hits
from bhidu_voice.vad import FRAME, frames
import pytest

SAMPLES = [  # (Devanagari or English text, tts lang, key words)
    ('रिमोट लाओ', 'hi', ['remote', 'laao']),
    ('भिडू, पानी लाओ', 'hi', ['paani', 'laao']),
    ('बेड के पास जाओ', 'hi', ['bed', 'paas', 'jao']),
    ('चार्ज पे जाओ', 'hi', ['charge', 'jao']),
    ('हाथ हिलाओ', 'hi', ['haath', 'hilao']),
    ('bring me the TV remote', 'en', ['bring', 'tv', 'remote']),
    ('go to the fridge', 'en', ['go', 'fridge']),
    ('fold my clothes', 'en', ['fold', 'clothes']),
]


def have(module, *paths):
    if importlib.util.find_spec(module) is None:
        return False
    return all(p.exists() for p in paths)


needs_piper = pytest.mark.skipif(
    not have('piper_tts', *[models.piper_path(v) for v in models.PIPER_VOICES.values()]),
    reason='piper-tts or its voices are not installed')
needs_vosk = pytest.mark.skipif(
    not have('vosk', *[models.vosk_path(m) for m in models.VOSK_MODELS.values()]),
    reason='vosk or its models are not installed')
needs_whisper = pytest.mark.skipif(
    not have('faster_whisper', models.whisper_root()), reason='faster-whisper is not installed')


@pytest.fixture(scope='module')
def speech():
    tts = make_tts('piper')
    return [(tts.synthesize(text, lang), keys) for text, lang, keys in SAMPLES]


@needs_piper
def test_piper_speaks_english_and_hindi_faster_than_real_time():
    import time
    tts = make_tts('piper')
    for text, lang in (('Bringing the TV remote.', 'en'), ('टीवी का रिमोट ला रहा हूँ।', 'hi')):
        start = time.monotonic()
        audio = tts.synthesize(text, lang)
        assert audio.seconds > 0.8
        assert time.monotonic() - start < audio.seconds


def recall(stt, speech):
    hits = total = 0
    for audio, keys in speech:
        t = stt.transcribe(audio)
        hits += keyword_hits(keys, t.text)
        total += len(keys)
        print(keys, '->', t.text, t.lang, round(t.confidence, 2))
    return hits / float(total)


@needs_piper
@needs_vosk
def test_vosk_hears_most_key_words(speech):
    assert recall(make_stt('vosk', {'grammar': False}), speech) >= 0.5


@needs_piper
@needs_vosk
@pytest.mark.skipif(not all(models.read_grammar(m) for m in models.VOSK_MODELS.values()),
                    reason='no word lists; run bhidu_voice_fetch --grammar')
def test_vosk_held_to_the_lexicon_hears_more(speech):
    held = recall(make_stt('vosk'), speech)
    free = recall(make_stt('vosk', {'grammar': False}), speech)
    print('lexicon %.2f, free %.2f' % (held, free))
    assert held >= free and held >= 0.6


@needs_piper
@needs_whisper
def test_whisper_base_hears_most_key_words(speech):
    assert recall(make_stt('whisper', {'model': 'base'}), speech) >= 0.5


@needs_piper
@needs_vosk
@pytest.mark.parametrize('text,lang,word', [('stop', 'en', 'stop'), ('रुको', 'hi', 'ruko'),
                                            ('बस', 'hi', 'bas')])
def test_stop_spotter_fires_within_half_a_second(text, lang, word):
    from bhidu_voice.spotter import KeywordSpotter
    if word == 'stop':
        spotter = KeywordSpotter(['stop'], models.VOSK_MODELS['en'])
    else:
        spotter = KeywordSpotter(['ruko', 'bas'], models.VOSK_MODELS['hi'],
                                 spellings={'ruko': ['रुको'], 'bas': ['बस']})
    said = make_tts('piper').synthesize(text, lang).resampled(STT_RATE)
    clip = Audio.silence(0.5).concat(said).concat(Audio.silence(1.5))
    end_of_word = 0.5 + said.seconds
    for i, f in enumerate(frames(clip)):
        got = spotter.push(f)
        if got:
            t = (i + 1) * FRAME / float(STT_RATE)
            print('%s heard %.2f s after the clip ended' % (word, t - end_of_word))
            assert got == word
            assert t - end_of_word < 0.5
            return
    pytest.fail('%s was never heard' % word)
