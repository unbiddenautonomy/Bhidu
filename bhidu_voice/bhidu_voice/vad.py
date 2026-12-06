"""End of speech: cut a stream of audio frames into utterances.

Silero VAD (the ONNX model bundled with faster-whisper) when it is installed, otherwise a
plain energy gate. Both keep a little audio before the first speech frame so no word loses
its start.
"""

from collections import deque

import numpy as np

from .audio import Audio, STT_RATE

FRAME = 512  # samples at 16 kHz, 32 ms: the frame size Silero expects


class EnergyGate:

    def __init__(self, threshold_db=-40.0):
        self.threshold = 10 ** (threshold_db / 20.0)

    def is_speech(self, frame):
        return float(np.sqrt(np.mean(frame ** 2))) > self.threshold


class SileroGate:

    def __init__(self, threshold=0.5, context_frames=8):
        from faster_whisper.vad import get_vad_model
        self.model = get_vad_model()
        self.threshold = threshold
        self.window = deque(maxlen=context_frames)

    def is_speech(self, frame):
        # The bundled model restarts its state on each call, so score a short window that
        # ends with this frame and read the last frame's probability.
        self.window.append(frame.astype(np.float32))
        prob = self.model(np.concatenate(self.window))
        return float(np.ravel(prob)[-1]) > self.threshold


def make_gate(kind='auto', **kw):
    if kind in ('auto', 'silero'):
        try:
            return SileroGate(**{k: v for k, v in kw.items() if k == 'threshold'})
        except Exception:
            if kind == 'silero':
                raise
    return EnergyGate(**{k: v for k, v in kw.items() if k == 'threshold_db'})


class Endpointer:
    """Feed 16 kHz frames; get back an Audio for each finished utterance."""

    def __init__(self, gate=None, pre_s=0.3, end_silence_s=0.7, max_s=8.0, min_s=0.25):
        self.gate = gate or EnergyGate()
        fs = FRAME / float(STT_RATE)
        self.pre = deque(maxlen=max(1, int(pre_s / fs)))
        self.end_frames = max(1, int(end_silence_s / fs))
        self.max_frames = int(max_s / fs)
        self.min_frames = int(min_s / fs)
        self.buf, self.silent, self.voiced = [], 0, 0

    def push(self, frame):
        speech = self.gate.is_speech(frame)
        if not self.buf:
            if speech:
                self.buf = list(self.pre) + [frame]
                self.voiced, self.silent = 1, 0
            else:
                self.pre.append(frame)
            return None
        self.buf.append(frame)
        if speech:
            self.voiced += 1
            self.silent = 0
        else:
            self.silent += 1
        if self.silent >= self.end_frames or len(self.buf) >= self.max_frames:
            done, self.buf = self.buf, []
            self.pre.clear()
            if self.voiced >= self.min_frames:
                return Audio(np.concatenate(done), STT_RATE)
        return None


def frames(audio):
    """Split a clip into Endpointer frames, padding the last one with silence."""
    s = audio.resampled(STT_RATE).samples
    pad = (-len(s)) % FRAME
    s = np.concatenate([s, np.zeros(pad, dtype=np.float32)])
    return [s[i:i + FRAME] for i in range(0, len(s), FRAME)]
