"""Fast tests of the parts with no model: audio, endpointing, scoring, registry, pipeline."""

from bhidu_voice.audio import Audio, read_wav, STT_RATE, write_wav
from bhidu_voice.bench import corpus_grammar, default_corpus, load_corpus
from bhidu_voice.devices import WavDirSink, WavFileSource
from bhidu_voice.engines import make_stt, make_tts, SpeechToText, TextToSpeech, Transcript
from bhidu_voice.pipeline import VoicePipeline
from bhidu_voice.scoring import keyword_hits, word_errors, words
from bhidu_voice.translit import has_devanagari, to_roman
from bhidu_voice.vad import Endpointer, EnergyGate, frames
import numpy as np
import pytest


def tone(seconds, rate=STT_RATE, amp=0.3):
    t = np.arange(int(seconds * rate)) / float(rate)
    return Audio((amp * np.sin(2 * np.pi * 300 * t)).astype(np.float32), rate)


def test_wav_round_trip_and_resample(tmp_path):
    a = tone(0.5, 22050)
    write_wav(tmp_path / 'a.wav', a)
    b = read_wav(tmp_path / 'a.wav')
    assert b.rate == 22050 and len(b.samples) == len(a.samples)
    assert np.max(np.abs(a.samples - b.samples)) < 1e-3
    c = b.resampled(STT_RATE)
    assert abs(c.seconds - 0.5) < 1e-3


def test_noise_has_the_asked_snr():
    a = tone(1.0)
    n = a.with_noise(10.0)
    noise = n.samples - a.samples
    snr = 10 * np.log10(np.mean(a.samples ** 2) / np.mean(noise ** 2))
    assert abs(snr - 10.0) < 0.5


def test_devanagari_folds_to_hinglish_spelling():
    assert to_roman('कपड़े समेट दो') == 'kapde samet do'
    assert to_roman('बेडशीट बदल दो') == 'bedsheet badal do'
    assert to_roman('remote laao') == 'remote laao'
    assert has_devanagari('रिमोट') and not has_devanagari('remote')


def test_scoring_ignores_script_and_spelling():
    assert word_errors('paani laao', 'पानी लाओ') == (0, 2)
    assert word_errors('remote kahan hai?', 'रिमोट कहाँ है') == (0, 3)
    assert word_errors('chappal bed ke paas rakh do', 'chappal ke paas rakh') == (2, 6)
    assert keyword_hits(['remote', 'laao'], 'रिमोट लाओ') == 2
    assert keyword_hits(['de do'], 'dupatta de') == 0
    assert words('Parle-G') == ['parle', 'g']


def test_corpus_has_the_sample_commands():
    cmds = load_corpus(default_corpus())
    assert len(cmds) >= 43
    assert len({c['id'] for c in cmds}) == len(cmds)
    for c in cmds:
        assert c['lang'] in ('en', 'hinglish')
        assert c['keys'], c['id']
        if c['lang'] == 'hinglish':
            assert has_devanagari(c['deva']), c['id']
            # Every key word must be in what is said, or synthetic speech can never hit it.
            assert keyword_hits(c['keys'], c['say']) == len(c['keys']), c['id']
            assert keyword_hits(c['keys'], c['deva']) >= len(c['keys']) - 1, c['id']
    assert 'रिमोट' in corpus_grammar(cmds) and 'remote' in corpus_grammar(cmds)


def test_registry_builds_by_name_and_refuses_unknown_names():
    assert isinstance(make_stt('scripted', {'text': 'hi'}), SpeechToText)
    assert isinstance(make_tts('tone'), TextToSpeech)
    with pytest.raises(ValueError):
        make_stt('nope')


def test_endpointer_cuts_three_utterances():
    clip = Audio.silence(0.5)
    for s in (0.6, 1.2, 0.4):
        clip = clip.concat(tone(s)).concat(Audio.silence(1.0))
    ep = Endpointer(EnergyGate())
    cuts = [u for u in (ep.push(f) for f in frames(clip)) if u is not None]
    assert len(cuts) == 3
    for got, want in zip(cuts, (0.6, 1.2, 0.4)):
        # utterance + pre-roll + end silence, within a frame or two
        assert want < got.seconds < want + 0.3 + 0.7 + 0.1


def test_endpointer_ignores_clicks_and_caps_long_speech():
    ep = Endpointer(EnergyGate(), max_s=2.0)
    clip = tone(0.05).concat(Audio.silence(1.0)).concat(tone(5.0))
    cuts = [u for u in (ep.push(f) for f in frames(clip)) if u is not None]
    assert len(cuts) == 2 and all(c.seconds <= 2.05 for c in cuts)


class FakeSpotter:
    """Reports 'ruko' on the n-th frame."""

    def __init__(self, at):
        self.at, self.n = at, 0

    def push(self, frame):
        self.n += 1
        return 'ruko' if self.n == self.at else None


def run(pipe, clip):
    return [t for t in (pipe.feed(f) for f in frames(clip)) if t is not None]


def test_pipeline_publishes_transcripts_and_speaks_replies(tmp_path):
    heard = []
    sink = WavDirSink(tmp_path)
    pipe = VoicePipeline(make_stt('scripted', {'text': 'remote laao', 'lang': 'hinglish'}),
                         make_tts('tone'), sink, Endpointer(EnergyGate()), on_heard=heard.append)
    run(pipe, Audio.silence(0.3).concat(tone(0.8)).concat(Audio.silence(1.0)))
    assert [(t.text, t.lang, t.extra['source']) for t in heard] == [
        ('remote laao', 'hinglish', 'mic')]
    pipe.hear_text('  idhar aao ')
    assert heard[-1].text == 'idhar aao' and heard[-1].confidence == 1.0
    path = pipe.say('Bringing the TV remote.')
    assert read_wav(path).seconds == pytest.approx(0.4, abs=0.01)
    assert pipe.say('   ') is None


def test_low_confidence_is_dropped():
    heard = []
    pipe = VoicePipeline(make_stt('scripted', {'text': 'mumble', 'confidence': 0.1}),
                         make_tts('tone'), WavDirSink('/tmp/bv_drop'), on_heard=heard.append)
    assert pipe.hear(tone(1.0)) is None and heard == []


def test_stop_word_stops_speech_and_never_reaches_the_parser():
    heard, stops = [], []

    class Sink:
        stopped = 0

        def play(self, audio):
            return None

        def stop(self):
            Sink.stopped += 1

    pipe = VoicePipeline(make_stt('scripted', {'text': 'ruko'}), make_tts('tone'), Sink(),
                         Endpointer(EnergyGate()), [FakeSpotter(at=20)], heard.append,
                         stops.append)
    run(pipe, Audio.silence(0.3).concat(tone(0.6)).concat(Audio.silence(1.0)))
    assert stops == ['ruko'] and Sink.stopped == 1 and heard == []
    # The next utterance is a normal command again.
    run(pipe, tone(0.6).concat(Audio.silence(1.0)))
    assert [t.text for t in heard] == ['ruko']


def test_wav_file_source_feeds_the_pipeline(tmp_path):
    for i, s in enumerate((0.5, 0.9)):
        write_wav(tmp_path / ('%d.wav' % i), tone(s, 22050))
    answers = {'13': 'first', '17': 'second'}  # clip lengths in tenths, with pre-roll and tail
    stt = make_stt('scripted', {'answers': answers, 'text': '?'})
    heard = []
    pipe = VoicePipeline(stt, make_tts('tone'), WavDirSink(tmp_path / 'out'),
                         Endpointer(EnergyGate()), on_heard=heard.append)
    for f in WavFileSource(sorted(tmp_path.glob('*.wav'))).frames():
        pipe.feed(f)
    assert len(heard) == 2


def test_transcript_defaults():
    t = Transcript('a', 0.5)
    assert t.lang == '' and t.extra == {}


def test_word_lists_are_read_per_model(tmp_path, monkeypatch):
    from bhidu_voice import models
    monkeypatch.setenv('BHIDU_VOICE_MODELS', str(tmp_path))
    assert models.read_grammar('m') is None
    models.grammar_path('m').parent.mkdir(parents=True)
    models.grammar_path('m').write_text('paani\nपानी\n\n', encoding='utf-8')
    assert models.read_grammar('m') == ['paani', 'पानी']
