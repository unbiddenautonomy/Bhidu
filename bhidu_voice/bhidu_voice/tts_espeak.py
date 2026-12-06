"""eSpeak NG text to speech, through its command line.

Robotic but tiny, with Hindi and Indian English voices; the fallback when no Piper voice
is installed (apt install espeak-ng).
"""

import shutil
import subprocess
import tempfile

from .audio import read_wav
from .engines import TextToSpeech
from .translit import has_devanagari


class EspeakTts(TextToSpeech):

    name = 'espeak'

    def __init__(self, voices=None, speed=150):
        self.exe = shutil.which('espeak-ng') or shutil.which('espeak')
        if not self.exe:
            raise FileNotFoundError('espeak-ng is not installed')
        self.voices = voices or {'en': 'en-in', 'hi': 'hi'}
        self.speed = speed

    def synthesize(self, text, lang='en'):
        voice = self.voices['hi'] if (lang == 'hi' or has_devanagari(text)) else self.voices['en']
        with tempfile.NamedTemporaryFile(suffix='.wav') as f:
            subprocess.run([self.exe, '-v', voice, '-s', str(self.speed), '-w', f.name, text],
                           check=True, capture_output=True)
            return read_wav(f.name)
