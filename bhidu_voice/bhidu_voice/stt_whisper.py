"""faster-whisper speech to text: Whisper on CTranslate2, int8 on the CPU.

Copes with free phrasing better than a fixed grammar. Language detection is held to the
languages in ``langs`` (English and Hindi by default), because small Whisper models often
take Hindi speech for Urdu. ``model`` can be a size ('tiny', 'base', 'small') or the path of
any CTranslate2 Whisper model, such as a converted Hinglish fine-tune.
"""

import math

from . import models
from .audio import STT_RATE
from .engines import SpeechToText, Transcript


class WhisperStt(SpeechToText):

    name = 'whisper'

    def __init__(self, model='base', compute_type='int8', threads=0, langs=('en', 'hi'),
                 beam_size=1, initial_prompt=None, out_lang=None):
        from faster_whisper import WhisperModel
        self.model = WhisperModel(model, device='cpu', compute_type=compute_type,
                                  cpu_threads=threads, download_root=str(models.whisper_root()))
        self.langs = list(langs) if langs else None
        self.beam_size = beam_size
        self.initial_prompt = initial_prompt
        self.out_lang = out_lang  # forced label, e.g. 'hinglish' for a Roman-script fine-tune
        self.label = 'whisper-%s' % model if '/' not in str(model) else 'whisper'

    def _language(self, samples, lang_hint):
        if lang_hint in ('en', 'hi'):
            return lang_hint
        if not self.langs:
            return None
        if len(self.langs) == 1:
            return self.langs[0]
        _, _, probs = self.model.detect_language(samples)
        allowed = [(p, lang) for lang, p in probs if lang in self.langs]
        return max(allowed)[1] if allowed else self.langs[0]

    def transcribe(self, audio, lang_hint=None):
        samples = audio.resampled(STT_RATE).samples
        if lang_hint == 'hinglish':
            lang_hint = 'hi'
        lang = self._language(samples, lang_hint)
        segments, info = self.model.transcribe(
            samples, language=lang, beam_size=self.beam_size, vad_filter=False,
            condition_on_previous_text=False, initial_prompt=self.initial_prompt)
        segments = list(segments)
        text = ' '.join(s.text.strip() for s in segments).strip()
        if not segments or not text:
            return Transcript('', 0.0, lang or '', self.label)
        logprob = sum(s.avg_logprob for s in segments) / len(segments)
        no_speech = max(s.no_speech_prob for s in segments)
        conf = max(0.0, min(1.0, math.exp(logprob) * (1.0 - no_speech)))
        return Transcript(text, conf, self.out_lang or lang or info.language, self.label,
                          {'detected': info.language})
