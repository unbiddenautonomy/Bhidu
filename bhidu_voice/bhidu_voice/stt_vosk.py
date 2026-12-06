"""Vosk speech to text: small Kaldi models, fast on a CPU, optionally held to a fixed word list.

One recogniser per language runs on each utterance (Indian English and Hindi by default), and
the one with the higher mean word confidence wins. Hinglish comes out of the Hindi model in
Devanagari, which the command parser's normaliser folds to Roman.
"""

import json

from . import models
from .audio import STT_RATE
from .engines import SpeechToText, Transcript


class VoskStt(SpeechToText):

    name = 'vosk'

    def __init__(self, models_by_lang=None, grammar=None, fetch=False):
        import vosk
        vosk.SetLogLevel(-1)
        # Vosk reads the grammar's JSON without decoding \u escapes, so keep Devanagari raw.
        self.grammar = (json.dumps(list(grammar) + ['[unk]'], ensure_ascii=False)
                        if grammar else None)
        self.models = {}
        for lang, name in (models_by_lang or models.VOSK_MODELS).items():
            path = models.fetch_vosk(name) if fetch else models.vosk_path(name)
            if not path.is_dir():
                raise FileNotFoundError('Vosk model %s is missing; run bhidu_voice_fetch' % path)
            self.models[lang] = vosk.Model(str(path))
        self._vosk = vosk

    def _run(self, model, pcm):
        if self.grammar:
            rec = self._vosk.KaldiRecognizer(model, STT_RATE, self.grammar)
        else:
            rec = self._vosk.KaldiRecognizer(model, STT_RATE)
        rec.SetWords(True)
        rec.AcceptWaveform(pcm)
        result = json.loads(rec.FinalResult())
        words = [w for w in result.get('result', []) if w.get('word') != '[unk]']
        text = ' '.join(w['word'] for w in words)
        conf = sum(w.get('conf', 0.0) for w in words) / len(words) if words else 0.0
        return text, conf

    def transcribe(self, audio, lang_hint=None):
        pcm = audio.resampled(STT_RATE).pcm16()
        langs = [lang_hint] if lang_hint in self.models else list(self.models)
        best = Transcript('', 0.0, '', self.name)
        tried = {}
        for lang in langs:
            text, conf = self._run(self.models[lang], pcm)
            tried[lang] = [text, round(conf, 3)]
            if text and conf > best.confidence:
                best = Transcript(text, conf, lang, self.name)
        best.extra['tried'] = tried
        return best
