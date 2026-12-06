"""Vosk speech to text: small Kaldi models, fast on a CPU, optionally held to a fixed word list.

One recogniser per language runs on each utterance (Indian English and Hindi by default), and
the one with the higher mean word confidence wins. Hinglish comes out of the Hindi model in
Devanagari, which the command parser's normaliser folds to Roman.

Grammar: by default each model is held to the word list in
``<models>/grammar/<model name>.txt`` when that file exists (``bhidu_voice_fetch --grammar``
writes it from Bhidu's lexicon), and decodes freely otherwise. ``grammar=False`` always
decodes freely; a list of words holds every model to that list.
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
        self.models, self.grammars = {}, {}
        for lang, name in (models_by_lang or models.VOSK_MODELS).items():
            path = models.fetch_vosk(name) if fetch else models.vosk_path(name)
            if not path.is_dir():
                raise FileNotFoundError('Vosk model %s is missing; run bhidu_voice_fetch' % path)
            self.models[lang] = vosk.Model(str(path))
            words = grammar
            if grammar is None:
                words = models.read_grammar(name)
            if words:
                # Vosk reads the JSON without decoding \u escapes, so keep Devanagari raw.
                self.grammars[lang] = json.dumps(list(words) + ['[unk]'], ensure_ascii=False)
        self._vosk = vosk
        self.label = 'vosk-grammar' if self.grammars else 'vosk'

    def _run(self, lang, pcm):
        model, grammar = self.models[lang], self.grammars.get(lang)
        if grammar:
            rec = self._vosk.KaldiRecognizer(model, STT_RATE, grammar)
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
        best = Transcript('', 0.0, '', self.label)
        tried = {}
        for lang in langs:
            text, conf = self._run(lang, pcm)
            tried[lang] = [text, round(conf, 3)]
            if text and conf > best.confidence:
                best = Transcript(text, conf, lang, self.label)
        best.extra['tried'] = tried
        return best
