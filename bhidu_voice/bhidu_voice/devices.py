"""Where audio comes from and goes to: wav files for tests and CI, ALSA for the real robot.

ALSA goes through the ``arecord`` and ``aplay`` commands (alsa-utils), which also reach
PipeWire and the ReSpeaker over USB, so no audio library is needed. Set ``device`` to the
ALSA name of the card, such as ``plughw:CARD=Array`` for the ReSpeaker, or leave it empty
for the default.
"""

from pathlib import Path
import subprocess
import time

from .audio import Audio, read_wav, STT_RATE, write_wav
from .vad import FRAME, frames


class WavDirSink:
    """Writes each spoken reply to a numbered wav file: the speaker in tests."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.count = 0

    def play(self, audio):
        self.count += 1
        path = self.folder / ('say_%03d.wav' % self.count)
        write_wav(path, audio)
        return path

    def stop(self):
        pass


class AlsaSink:
    """Plays through aplay. ``stop`` cuts the current reply, for barge-in and the stop word."""

    def __init__(self, device=''):
        self.device = device
        self.proc = None

    def play(self, audio):
        self.stop()
        cmd = ['aplay', '-q', '-t', 'raw', '-f', 'S16_LE', '-c', '1', '-r', str(audio.rate)]
        if self.device:
            cmd += ['-D', self.device]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        try:
            self.proc.stdin.write(audio.pcm16())
            self.proc.stdin.close()
        except BrokenPipeError:
            pass
        self.proc.wait()

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


class WavFileSource:
    """Yields 16 kHz frames from wav files, with silence between them, like a microphone."""

    def __init__(self, paths, gap_s=1.0, realtime=False):
        self.paths = [Path(p) for p in paths]
        self.gap_s, self.realtime = gap_s, realtime

    def frames(self):
        for p in self.paths:
            clip = read_wav(p).concat(Audio.silence(self.gap_s, STT_RATE))
            for f in frames(clip):
                if self.realtime:
                    time.sleep(FRAME / float(STT_RATE))
                yield f


class AlsaSource:
    """Yields 16 kHz mono frames from arecord until closed."""

    def __init__(self, device=''):
        self.device = device
        self.proc = None

    def frames(self):
        cmd = ['arecord', '-q', '-t', 'raw', '-f', 'S16_LE', '-c', '1', '-r', str(STT_RATE)]
        if self.device:
            cmd += ['-D', self.device]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
        size = FRAME * 2
        while True:
            data = self.proc.stdout.read(size)
            if len(data) < size:
                return
            yield Audio.from_pcm16(data, STT_RATE).samples

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
