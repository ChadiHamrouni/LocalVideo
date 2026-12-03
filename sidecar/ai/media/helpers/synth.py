"""Sound synthesis for the composer (numpy): envelopes, zero-phase filters, a band-limited saw, convolution reverb,
and the one-shot voices (pluck, lead, bass note, kick, hat, clap, crash)."""

from __future__ import annotations

import re

import numpy as np

SR = 44100
A4 = 440.0
_PITCH = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def midi_hz(n: float) -> float:
    return A4 * 2 ** ((n - 69) / 12)


def note_midi(name: str) -> int:
    """A note name like "A3", "F#2" or "Bb3" as a MIDI number (A3 = 57)."""
    m = re.fullmatch(r"([A-G])([#b]?)(-?\d)", name.strip())
    if not m:
        raise ValueError(f"not a note name: {name!r}")
    return 12 * (int(m.group(3)) + 1) + _PITCH[m.group(1)] + {"#": 1, "b": -1, "": 0}[m.group(2)]


def env(n: int, a: float, r: float, sustain: float = 1.0) -> np.ndarray:
    t = np.arange(n) / SR
    e = np.minimum(1.0, t / max(a, 1e-4)) * sustain
    rel = np.clip((t - (n / SR - r)) / max(r, 1e-4), 0, 1)
    return e * (1 - rel) ** 2


def _filter(x: np.ndarray, response) -> np.ndarray:
    """Zero-phase filter in the frequency domain. Padded to a fast FFT length: arbitrary lengths with large
    prime factors are many times slower."""
    from scipy.fft import irfft, next_fast_len, rfft

    n = len(x)
    m = next_fast_len(n, real=True)
    h = response(np.fft.rfftfreq(m, 1 / SR))
    y = irfft(rfft(x, m, axis=0, workers=-1) * (h[:, None] if x.ndim == 2 else h), m, axis=0, workers=-1)
    return y[:n]


def lowpass(x: np.ndarray, cutoff: float, poles: int = 2) -> np.ndarray:
    return _filter(x, lambda f: 1 / (1 + (f / cutoff) ** (2 * poles)) ** 0.5)


def highpass(x: np.ndarray, cutoff: float) -> np.ndarray:
    return _filter(x, lambda f: 1 / (1 + (cutoff / np.maximum(f, 1e-3)) ** 4) ** 0.5)


_SAW_TABLES: dict[int, np.ndarray] = {}
_TABLE = 4096


def saw(freq: float, n: int, phase: float = 0.0, harmonics: int = 14) -> np.ndarray:
    """Band-limited saw (harmonics up to 12 kHz) read from a cached one-cycle wavetable."""
    h = max(1, min(harmonics, int(12000 // max(freq, 1.0))))
    tab = _SAW_TABLES.get(h)
    if tab is None:
        ph = np.arange(_TABLE) / _TABLE * 2 * np.pi
        tab = _SAW_TABLES[h] = sum(np.sin(k * ph) / k for k in range(1, h + 1))
    idx = ((freq * np.arange(n) / SR + phase / (2 * np.pi)) % 1.0) * _TABLE
    i0 = idx.astype(np.int64)
    frac = idx - i0
    return (tab[i0] * (1 - frac) + tab[(i0 + 1) % _TABLE] * frac) * 0.6


def reverb(x: np.ndarray, seconds: float = 2.6, seed: int = 3) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n_ir = int(seconds * SR)
    t = np.arange(n_ir) / SR
    ir = rng.standard_normal((n_ir, 2)) * np.exp(-t / (seconds / 6.0))[:, None]
    ir = lowpass(ir, 5200)
    ir[: int(0.012 * SR)] = 0  # pre-delay
    ir /= np.sqrt((ir**2).sum(axis=0, keepdims=True)) + 1e-9
    n = len(x) + n_ir
    size = 1 << int(np.ceil(np.log2(n)))
    y = np.fft.irfft(np.fft.rfft(x, size, axis=0) * np.fft.rfft(ir, size, axis=0), size, axis=0)
    return y[: len(x)]


# ---- voices
def pluck(f: float, n: int) -> np.ndarray:
    t = np.arange(n) / SR
    tone = np.sin(2 * np.pi * f * t) + 0.35 * np.sin(4 * np.pi * f * t) + 0.12 * np.sin(6 * np.pi * f * t)
    return tone * np.exp(-t / 0.16) * np.minimum(1, t / 0.003)


def lead_tone(f: float, n: int) -> np.ndarray:
    t = np.arange(n) / SR
    x = saw(f, n, harmonics=8) + 0.5 * saw(f * 2 ** (0.07 / 12), n, phase=1.3, harmonics=8)
    return x * np.minimum(1, t / 0.012) * np.exp(-t / 0.42)


def bass_note(f: float, n: int, decay: float) -> np.ndarray:
    t = np.arange(n) / SR
    return (np.sin(2 * np.pi * f * t) + 0.18 * np.sin(4 * np.pi * f * t)) * np.minimum(1, t / 0.006) * np.exp(-t / decay)


def kick() -> np.ndarray:
    n = int(0.42 * SR)
    t = np.arange(n) / SR
    f = 46 + 110 * np.exp(-t / 0.035)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.16) * 0.9


def hat(rng: np.random.Generator) -> np.ndarray:
    n = int(0.06 * SR)
    x = highpass(rng.standard_normal(n), 7000)
    return x * np.exp(-np.arange(n) / SR / 0.012) * 0.6


def clap(rng: np.random.Generator) -> np.ndarray:
    n = int(0.25 * SR)
    x = highpass(lowpass(rng.standard_normal(n), 3500), 900)
    e = np.zeros(n)
    for j, off in enumerate((0.0, 0.011, 0.023)):
        s = int(off * SR)
        e[s:] += np.exp(-(np.arange(n - s)) / SR / (0.008 if j < 2 else 0.09))
    return x * e * 0.32


def crash(rng: np.random.Generator) -> np.ndarray:
    n = int(1.6 * SR)
    t = np.arange(n) / SR
    x = highpass(rng.standard_normal((n, 2)), 5500)
    return x * (np.exp(-t / 0.55) * np.minimum(1, t / 0.002))[:, None] * 0.16
