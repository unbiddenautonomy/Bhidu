"""Piper text to speech: small VITS voices in ONNX, faster than real time on a CPU.

One voice per language. Hinglish written in Roman script goes to the English voice and
Hinglish in Devanagari to the Hindi voice, so the reply phrase table decides how it sounds.
Licence: the current piper-tts package (OHF-Voice/piper1-gpl) is GPL-3.0; each voice has its
own licence in its model card. Both matter only if Bhidu is ever sold.
"""

import numpy as np

from . import models
from .audio import Audio
from .engines import TextToSpeech
from .translit import has_devanagari


class PiperTts(TextToSpeech):

    name = 'piper'

    def __init__(self, voices=None, length_scale=None, fetch=False):
        try:
            from piper_tts import PiperVoice, SynthesisConfig
        except ImportError:  # piper-tts before 1.4
            from piper import PiperVoice, SynthesisConfig
        self._config = SynthesisConfig(length_scale=length_scale) if length_scale else None
        self.voices = {}
        for lang, voice in (voices or models.PIPER_VOICES).items():
            path = models.fetch_piper(voice) if fetch else models.piper_path(voice)
            if not path.is_file():
                raise FileNotFoundError('Piper voice %s is missing; run bhidu_voice_fetch' % path)
            self.voices[lang] = PiperVoice.load(str(path))

    def voice_for(self, text, lang):
        if 'hi' in self.voices and (lang == 'hi' or has_devanagari(text)):
            return self.voices['hi']
        return self.voices.get('en') or next(iter(self.voices.values()))

    def synthesize(self, text, lang='en'):
        voice = self.voice_for(text, lang)
        chunks = list(voice.synthesize(text, self._config))
        if not chunks:
            return Audio(np.zeros(0, dtype=np.float32), voice.config.sample_rate)
        samples = np.concatenate([c.audio_float_array for c in chunks]).astype(np.float32)
        return Audio(samples, chunks[0].sample_rate)
