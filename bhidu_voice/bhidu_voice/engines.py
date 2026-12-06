"""The two plugin interfaces and the registry that builds an engine from its name in config.

A speech-to-text engine turns one utterance into a ``Transcript``. A text-to-speech engine
turns text into ``Audio``. Engines are registered by name, and their heavy imports happen
only when one is built, so a machine without Vosk or Piper can still load the rest.
"""

from dataclasses import dataclass, field
import importlib

LANGS = ('en', 'hi', 'hinglish')


@dataclass
class Transcript:

    text: str
    confidence: float  # 0 to 1; 1.0 for typed text
    lang: str = ''  # 'en', 'hi', 'hinglish' or '' when unknown
    engine: str = ''
    extra: dict = field(default_factory=dict)  # engine details, for logs only


class SpeechToText:
    """transcribe(audio) -> Transcript. ``lang_hint`` is a wish, not a promise."""

    name = 'base'

    def transcribe(self, audio, lang_hint=None):
        raise NotImplementedError


class TextToSpeech:
    """synthesize(text, lang) -> Audio. Speaking it is the sink's job, see ``devices``."""

    name = 'base'

    def synthesize(self, text, lang='en'):
        raise NotImplementedError


# name -> 'module:Class'. Add an engine by adding a line here.
STT_ENGINES = {
    'vosk': 'bhidu_voice.stt_vosk:VoskStt',
    'whisper': 'bhidu_voice.stt_whisper:WhisperStt',
    'scripted': 'bhidu_voice.fakes:ScriptedStt',
}
TTS_ENGINES = {
    'piper': 'bhidu_voice.tts_piper:PiperTts',
    'espeak': 'bhidu_voice.tts_espeak:EspeakTts',
    'tone': 'bhidu_voice.fakes:ToneTts',
}


def _build(table, kind, name, options):
    if name not in table:
        raise ValueError('unknown %s engine %r; known: %s'
                         % (kind, name, ', '.join(sorted(table))))
    module, cls = table[name].split(':')
    return getattr(importlib.import_module(module), cls)(**(options or {}))


def make_stt(name, options=None):
    return _build(STT_ENGINES, 'speech-to-text', name, options)


def make_tts(name, options=None):
    return _build(TTS_ENGINES, 'text-to-speech', name, options)
