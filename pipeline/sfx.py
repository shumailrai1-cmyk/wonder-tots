"""Stage 3b: original sound effects, synthesised from scratch (no samples, no licensing)."""
import numpy as np

from .voice import SR, write_wav


def _t(d):
    return np.arange(int(d * SR)) / SR


def boing():
    t = _t(0.45)
    f = 260 + 380 * np.sin(np.pi * np.clip(t / 0.18, 0, 1)) * np.exp(-t * 5)
    return 0.5 * np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 7)


def pop():
    t = _t(0.12)
    f = 500 + 1800 * t / 0.12
    return 0.45 * np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 28)


def whoosh(rng):
    t = _t(0.7)
    noise = rng.standard_normal(len(t))
    k = 40
    low = np.convolve(noise, np.ones(k) / k, mode="same")
    return 0.7 * low * np.sin(np.pi * t / 0.7) ** 2


def sparkle(rng):
    t = _t(1.1)
    out = np.zeros_like(t)
    for i, f in enumerate((1568, 1976, 2349, 2794, 3136, 3951)):
        s = int(i * 0.07 * SR)
        d = t[: len(t) - s]
        out[s:] += 0.18 * np.sin(2 * np.pi * f * d) * np.exp(-d * 5)
    return out


def tada():
    t = _t(1.6)
    out = np.zeros_like(t)
    for start, notes in ((0.0, (523, 659, 784)), (0.22, (659, 784, 1047))):
        s = int(start * SR)
        d = t[: len(t) - s]
        for f in notes:
            out[s:] += 0.18 * (np.sin(2 * np.pi * f * d) + 0.3 * np.sin(4 * np.pi * f * d)) * np.exp(-d * 2.2)
    return out


def _put(master, start, snd):
    i = int(start * SR)
    if i < 0 or i >= len(master):
        return
    seg = snd[: len(master) - i]
    master[i:i + len(seg)] += seg


def build(timeline, out_path):
    rng = np.random.default_rng(7)
    master = np.zeros(int((timeline["duration"] + 1) * SR))
    _put(master, 0.35, sparkle(rng))                                   # title card
    for ln in timeline["lines"]:
        if ln["action"] == "jump":
            _put(master, ln["start"] + 0.25, boing())
        if ln["emotion"] == "surprised":
            _put(master, ln["start"] - 0.05, pop())
    for sc in timeline["scenes"][1:]:
        _put(master, sc["start"] - 0.55, whoosh(rng))                   # scene change
    _put(master, timeline["outro_start"] + 0.1, tada())                 # end card
    master /= max(1.0, np.abs(master).max() / 0.8)
    write_wav(out_path, master, SR)
    return out_path
