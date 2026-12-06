"""Engines with no model, for tests and for running the pipeline on a machine without models."""

import json
from pathlib import Path

import numpy as np

from .audio import Audio
from .engines import SpeechToText, TextToSpeech, Transcript


class ScriptedStt(SpeechToText):
    """Returns a fixed answer, or the answer for the clip's length from a table.

    ``answers`` maps a clip length in tenths of a second to text, which is how ToneTts
    output finds its way back to its text in round-trip tests.
    """

    name = 'scripted'

    def __init__(self, text='', confidence=0.9, lang='en', answers=None, answers_file=None):
        self.text, self.confidence, self.lang = text, confidence, lang
        self.answers = dict(answers or {})
        if answers_file:
            self.answers.update(json.loads(Path(answers_file).read_text()))

    def transcribe(self, audio, lang_hint=None):
        key = str(int(round(audio.seconds * 10)))
        text = self.answers.get(key, self.text)
        return Transcript(text, self.confidence if text else 0.0, self.lang, self.name)


class ToneTts(TextToSpeech):
    """A beep 0.1 s long per word: shows that speech would happen, and roughly how long."""

    name = 'tone'

    def __init__(self, rate=16000, hz=440.0):
        self.rate, self.hz = rate, hz

    def synthesize(self, text, lang='en'):
        seconds = 0.1 * max(1, len(text.split()))
        t = np.arange(int(seconds * self.rate)) / float(self.rate)
        return Audio((0.3 * np.sin(2 * np.pi * self.hz * t)).astype(np.float32), self.rate)
