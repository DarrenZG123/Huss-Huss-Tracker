"""The HUSS sound: the clips in sounds/, otherwise a synthesized one.

sounds/ holds the three husses cut from the myinstants "huss huss huss" clip
(the full clip is in sounds/original/, which isn't played). They play in order,
huss_1, huss_2, huss_3, then back to huss_1. Any .wav, .mp3, .ogg or .flac you
add to sounds/ joins the cycle in filename order. One HUSS in five (at random)
plays its huss slowed + reverb instead.

Clips overlap: a HUSS starts its sound straight away even if the last one is
still going. At most MAX_VOICES play at once; a HUSS past that cuts off the
oldest so the newest swipe is always heard.
"""

import random
import threading
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).parent
SOUND_DIR = HERE / "sounds"
FORMATS = {".wav", ".mp3", ".ogg", ".flac"}
RATE = 44100  # every clip is converted to this, in stereo
MAX_VOICES = 2
FADE = int(RATE * 0.008)  # quick fade on a cut-off clip, so it doesn't click

# Now and then a huss comes out slowed + reverb.
SLOWED_CHANCE = 1 / 5
SLOW = 0.75  # playback speed; slower is also lower
REVERB_S = 2.2  # how long the reverb tail rings
WET = 0.8  # reverb level against the huss itself


def _band(noise, low, high, rate):
    """Keep only the frequencies between low and high Hz."""
    spectrum = np.fft.rfft(noise)
    freqs = np.fft.rfftfreq(len(noise), 1 / rate)
    spectrum[(freqs < low) | (freqs > high)] = 0
    return np.fft.irfft(spectrum, len(noise))


def _envelope(n, attack, release):
    """Rise over `attack` samples, then fall away exponentially."""
    env = np.ones(n)
    attack = max(1, attack)
    env[:attack] = np.linspace(0, 1, attack) ** 2
    env[attack:] = np.exp(-np.linspace(0, release, n - attack))
    return env


def synthesize(seed):
    """A whispered "huss": a breathy "hu" sliding into a hissy "ss"."""
    rng = np.random.default_rng(seed)
    pitch = rng.uniform(0.85, 1.2)
    n = int(RATE * 0.42)

    hu = _band(rng.standard_normal(n), 450 * pitch, 1900 * pitch, RATE)
    hu *= _envelope(n, int(RATE * 0.03), 9)

    ss = _band(rng.standard_normal(n), 3800 * pitch, 9500, RATE)
    ss *= _envelope(n, int(RATE * 0.12), 5)

    sound = hu / np.abs(hu).max() * 0.9 + ss / np.abs(ss).max() * 0.6
    fade = int(RATE * 0.02)
    sound[-fade:] *= np.linspace(1, 0, fade)
    return sound / np.abs(sound).max() * 0.85


def _stereo(samples):
    samples = np.asarray(samples, np.float32)
    if samples.ndim == 1:
        samples = samples[:, None]
    if samples.shape[1] == 1:
        samples = np.repeat(samples, 2, axis=1)
    return np.ascontiguousarray(samples[:, :2])


def _resample(data, factor):
    """Stretch to `factor` times as many samples (linear interpolation)."""
    n = int(len(data) * factor)
    old, new = np.arange(len(data)), np.linspace(0, len(data) - 1, n)
    return np.stack([np.interp(new, old, ch) for ch in data.T], axis=1)


def _load(path):
    data, rate = sf.read(str(path), always_2d=True, dtype="float32")
    if rate != RATE:
        data = _resample(data, RATE / rate)
    return _stereo(data)


def _impulse(seed=7):
    """A synthetic hall: decaying noise, a bit different in each ear."""
    rng = np.random.default_rng(seed)
    n = int(RATE * REVERB_S)
    t = np.arange(n) / RATE
    decay = np.exp(-6.9 * t / REVERB_S)  # 60 dB quieter by the end
    ir = rng.standard_normal((n, 2)) * decay[:, None]
    # Darker as it rings: roll off the highs.
    spectrum = np.fft.rfft(ir, axis=0)
    freqs = np.fft.rfftfreq(n, 1 / RATE)
    spectrum /= (1 + (freqs / 3500) ** 2)[:, None]
    ir = np.fft.irfft(spectrum, n, axis=0)
    ir = np.vstack([np.zeros((int(RATE * 0.025), 2)), ir])  # pre-delay
    return ir


def slowed_reverb(clip, ir):
    """The clip at SLOW speed (and pitch) with a long reverb tail."""
    dry = _resample(clip, 1 / SLOW)
    n = len(dry) + len(ir) - 1
    size = 1 << (n - 1).bit_length()
    wet = np.fft.irfft(np.fft.rfft(dry, size, axis=0) * np.fft.rfft(ir, size, axis=0), size, axis=0)[:n]
    # Wet as loud as the dry huss over the huss itself, so the tail swells out of it.
    wet *= np.sqrt(np.mean(dry**2) / np.mean(wet[: len(dry)] ** 2))
    out = wet * WET
    out[: len(dry)] += dry
    fade = int(RATE * 0.05)
    out[-fade:] *= np.linspace(1, 0, fade)[:, None]
    return _stereo(out / np.abs(out).max() * 0.9)


class HussSound:
    def __init__(self, muted=False):
        self.muted = muted
        sources = sorted(
            p for p in SOUND_DIR.glob("*") if p.suffix.lower() in FORMATS
        ) if SOUND_DIR.exists() else []
        self.names = [p.name for p in sources]
        self.clips = [_load(p) for p in sources]
        self.custom = bool(self.clips)
        if not self.clips:
            self.names = [f"synth_{i}" for i in range(3)]
            self.clips = [_stereo(synthesize(seed=i)) for i in range(3)]
        ir = _impulse()
        self.slowed = [slowed_reverb(clip, ir) for clip in self.clips]
        self.next = 0  # which clip plays on the next HUSS
        self.voices = []  # [clip, position, fading]
        self.lock = threading.Lock()
        self.stream = None
        if not muted:
            self._open()

    def _open(self):
        try:
            import sounddevice as sd

            self.stream = sd.OutputStream(
                samplerate=RATE, channels=2, dtype="float32",
                latency="low", callback=self._mix,
            )
            self.stream.start()
        except Exception as err:  # no audio device: carry on silently
            print(f"Sound is off ({err}).")
            self.stream = None

    def _mix(self, out, frames, _time, _status):
        out.fill(0)
        with self.lock:
            alive = []
            for voice in self.voices:
                clip, pos, fading = voice
                if fading:  # cut off: play a few ms more, fading to silence
                    n = min(frames, len(clip) - pos, FADE)
                    ramp = np.linspace(1, 0, n, dtype=np.float32)[:, None]
                    out[:n] += clip[pos : pos + n] * ramp
                    continue
                n = min(frames, len(clip) - pos)
                out[:n] += clip[pos : pos + n]
                voice[1] = pos + n
                if voice[1] < len(clip):
                    alive.append(voice)
            self.voices = alive
        np.clip(out, -1, 1, out=out)

    def play(self):
        """Start the next huss in the cycle. Returns (its name, whether slowed)."""
        slowed = random.random() < SLOWED_CHANCE
        name = self.names[self.next]
        clip = (self.slowed if slowed else self.clips)[self.next]
        self.next = (self.next + 1) % len(self.clips)
        if self.muted or self.stream is None:
            return name, slowed
        with self.lock:
            playing = [v for v in self.voices if not v[2]]
            while len(playing) >= MAX_VOICES:  # cut off the oldest
                playing.pop(0)[2] = True
            self.voices.append([clip, 0, False])
        return name, slowed

    def set_muted(self, muted):
        self.muted = muted
        if not muted and self.stream is None:
            self._open()
