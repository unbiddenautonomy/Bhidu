"""The voice loop without ROS: frames in, transcripts and stop events out, replies spoken.

ROS, a test or a terminal tool wires the callbacks; nothing here knows where they go.
"""

import logging
import time

from .engines import Transcript
from .vad import Endpointer

log = logging.getLogger('bhidu_voice')


class VoicePipeline:

    def __init__(self, stt, tts, sink, endpointer=None, stop_spotters=(), on_heard=None,
                 on_stop=None, min_confidence=0.3, deaf_while_speaking=True):
        self.stt, self.tts, self.sink = stt, tts, sink
        self.endpointer = endpointer or Endpointer()
        self.stop_spotters = list(stop_spotters)
        self.on_heard = on_heard or (lambda t: None)
        self.on_stop = on_stop or (lambda word: None)
        self.min_confidence = min_confidence
        self.deaf_while_speaking = deaf_while_speaking
        self.speaking = False
        self._stopped_in_utterance = False

    def feed(self, frame):
        """One 16 kHz frame from the microphone. Returns a Transcript when one is published."""
        for spotter in self.stop_spotters:
            word = spotter.push(frame)
            if word:
                log.info('stop word %r', word)
                self.sink.stop()
                self.on_stop(word)
                self._stopped_in_utterance = True
        if self.speaking and self.deaf_while_speaking:
            return None
        utterance = self.endpointer.push(frame)
        if utterance is None:
            return None
        if self._stopped_in_utterance:
            # A stop is handled by the spotter; it never also goes to the command parser.
            self._stopped_in_utterance = False
            return None
        return self.hear(utterance, source='mic')

    def hear(self, audio, source='file', lang_hint=None):
        start = time.monotonic()
        t = self.stt.transcribe(audio, lang_hint)
        t.extra['seconds'] = round(time.monotonic() - start, 3)
        t.extra['source'] = source
        if not t.text or t.confidence < self.min_confidence:
            log.info('dropped %r (confidence %.2f)', t.text, t.confidence)
            return None
        self.on_heard(t)
        return t

    def hear_text(self, text, lang='', source='text'):
        """Typed text joins the same path with confidence 1.0."""
        t = Transcript(text.strip(), 1.0, lang, 'text', {'source': source})
        if t.text:
            self.on_heard(t)
            return t
        return None

    def say(self, text, lang='en'):
        if not text.strip():
            return None
        self.speaking = True
        try:
            audio = self.tts.synthesize(text, lang)
            return self.sink.play(audio)
        finally:
            self.speaking = False
