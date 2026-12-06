"""Always-on keyword spotting for the wake word and the stop words, on a Vosk grammar.

A recogniser limited to a handful of words runs on every frame, with no wake word and no
end of speech, and reports a word as soon as Vosk's partial result holds it. This is the
baseline until openWakeWord models for "Bhidu" and the stop words are trained.
"""

import json

from . import models
from .audio import Audio, STT_RATE

STOP_WORDS = ('stop', 'ruko', 'bas')
WAKE_WORDS = ('bhidu',)


class KeywordSpotter:

    def __init__(self, words, model=None, spellings=None):
        """``spellings`` maps each word to the forms the model's vocabulary has for it."""
        import vosk
        vosk.SetLogLevel(-1)
        path = models.vosk_path(model or models.VOSK_MODELS['en'])
        if not path.is_dir():
            raise FileNotFoundError('Vosk model %s is missing; run bhidu_voice_fetch' % path)
        self.spellings = {w: list((spellings or {}).get(w, [w])) for w in words}
        self.lookup = {s: w for w, forms in self.spellings.items() for s in forms}
        grammar = sorted(self.lookup) + ['[unk]']
        # Vosk reads the grammar's JSON without decoding \u escapes, so keep Devanagari raw.
        grammar = json.dumps(grammar, ensure_ascii=False)
        self.rec = vosk.KaldiRecognizer(vosk.Model(str(path)), STT_RATE, grammar)
        self._seen = set()

    def push(self, frame):
        """Feed one 16 kHz frame. Returns the keyword heard, once per utterance, or None."""
        pcm = Audio(frame, STT_RATE).pcm16()
        if self.rec.AcceptWaveform(pcm):
            text = json.loads(self.rec.Result()).get('text', '')
            hit = self._match(text)
            self._seen = set()
            return hit
        return self._match(json.loads(self.rec.PartialResult()).get('partial', ''))

    def _match(self, text):
        for token in text.split():
            word = self.lookup.get(token)
            if word and word not in self._seen:
                self._seen.add(word)
                return word
        return None
