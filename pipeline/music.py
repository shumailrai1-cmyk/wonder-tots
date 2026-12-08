"""Stage 3a: original background music, synthesised from scratch (no samples, no licensing).

A soft marimba-style melody over simple chords in a major pentatonic scale, with a gentle bass.
Key, tempo and melody are seeded per episode so videos do not all sound the same.
"""
import numpy as np

from .voice import SR, write_wav

CHORDS = [(48, 52, 55), (45, 48, 52), (41, 45, 48), (43, 47, 50)]   # I vi IV V in C
PENT = [60, 62, 64, 67, 69, 72, 74]


def _hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def _note(freq, dur, vel=0.3, bright=1.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    env = np.exp(-t * (3.2 + 0.5 * bright))
    ramp = int(0.004 * SR)
    env[:ramp] *= np.linspace(0, 1, ramp)
    tone = np.sin(2 * np.pi * freq * t) + 0.35 * np.sin(2 * np.pi * freq * 3.0 * t) * np.exp(-t * 9)
    return vel * env * tone


def _add(mix, start_s, snd):
    i = int(start_s * SR)
    if 0 <= i < len(mix):
        seg = snd[: len(mix) - i]
        mix[i:i + len(seg)] += seg


def build(duration, seed, out_path):
    rng = np.random.default_rng(seed)
    bpm = int(rng.choice([88, 96, 104]))
    shift = int(rng.choice([0, 2, 5, 7]))              # transposition in semitones
    beat = 60.0 / bpm
    mix = np.zeros(int((duration + 1) * SR))
    prev = int(rng.integers(len(PENT)))
    t, bar = 0.0, 0
    while t < duration:
        chord = CHORDS[bar % 4]
        for k, m in enumerate(chord):
            _add(mix, t + k * beat, _note(_hz(m + shift), 1.6, 0.15))
        _add(mix, t, _note(_hz(chord[0] - 12 + shift), 1.2, 0.22))            # bass on beat 1
        _add(mix, t + 2 * beat, _note(_hz(chord[0] - 12 + shift), 1.0, 0.16))  # and beat 3
        for h in range(8):
            if rng.random() < 0.25:
                continue
            prev = int(np.clip(prev + rng.choice([-2, -1, -1, 0, 1, 1, 2]), 0, len(PENT) - 1))
            _add(mix, t + h * beat / 2, _note(_hz(PENT[prev] + shift), 0.9, 0.2, bright=1.5))
        t += 4 * beat
        bar += 1
    fade = min(len(mix), int(2.5 * SR))
    mix[-fade:] *= np.linspace(1, 0, fade)
    mix /= max(1e-6, np.abs(mix).max()) / 0.8
    write_wav(out_path, mix, SR)
    return out_path
