"""Audio clips: mono float32 samples in [-1, 1] at a known rate, plus wav reading and writing."""

from dataclasses import dataclass
import wave

import numpy as np

STT_RATE = 16000


@dataclass
class Audio:

    samples: np.ndarray
    rate: int

    @property
    def seconds(self):
        return len(self.samples) / float(self.rate)

    def resampled(self, rate):
        """Resample by linear interpolation. Good enough for speech going into a recogniser."""
        if rate == self.rate or len(self.samples) == 0:
            return Audio(self.samples.astype(np.float32), rate)
        n = int(round(len(self.samples) * rate / float(self.rate)))
        x_old = np.arange(len(self.samples), dtype=np.float64) / self.rate
        x_new = np.arange(n, dtype=np.float64) / rate
        return Audio(np.interp(x_new, x_old, self.samples).astype(np.float32), rate)

    def pcm16(self):
        """Return the samples as little-endian 16-bit PCM bytes."""
        clipped = np.clip(self.samples, -1.0, 1.0)
        return (clipped * 32767.0).astype('<i2').tobytes()

    @staticmethod
    def from_pcm16(data, rate):
        return Audio(np.frombuffer(data, dtype='<i2').astype(np.float32) / 32768.0, rate)

    @staticmethod
    def silence(seconds, rate=STT_RATE):
        return Audio(np.zeros(int(seconds * rate), dtype=np.float32), rate)

    def concat(self, other):
        other = other.resampled(self.rate)
        return Audio(np.concatenate([self.samples, other.samples]), self.rate)

    def with_noise(self, snr_db, seed=0):
        """Return the same clip with white noise added at the given signal-to-noise ratio."""
        rng = np.random.default_rng(seed)
        power = float(np.mean(self.samples ** 2)) or 1e-9
        noise = rng.normal(0.0, np.sqrt(power / (10 ** (snr_db / 10.0))), len(self.samples))
        return Audio((self.samples + noise).astype(np.float32), self.rate)


def read_wav(path):
    """Read a 16-bit PCM wav file, mixing any channels down to mono."""
    with wave.open(str(path), 'rb') as w:
        if w.getsampwidth() != 2:
            raise ValueError('%s: only 16-bit PCM wav is supported' % path)
        channels, rate = w.getnchannels(), w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').astype(np.float32)
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return Audio(data / 32768.0, rate)


def write_wav(path, audio):
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(audio.rate)
        w.writeframes(audio.pcm16())
