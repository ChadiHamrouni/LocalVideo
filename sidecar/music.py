"""Procedural launch-music composer (royalty-free, deterministic, numpy only).

Writes a modern minimal electronic bed whose arrangement follows the film:
  intro (pad) -> groove (arp, bass, hats, half-time kick) -> drop (four-on-the-floor, claps, pump)
  -> break (pad + arp) -> outro (resolving chord, long tail).
Section changes snap to bar lines; a noise riser leads into the drop and a low impact lands on it.
"""
from __future__ import annotations

import numpy as np
import soundfile as sf

SR = 44100
A4 = 440.0


def midi_hz(n: float) -> float:
    return A4 * 2 ** ((n - 69) / 12)


# A minor: Am - F - C - G (one chord per bar), voiced around middle C.
PROGRESSION = [
    {"root": 45, "pad": [57, 60, 64, 69], "arp": [69, 72, 76, 79]},  # Am
    {"root": 41, "pad": [57, 60, 65, 69], "arp": [69, 72, 77, 81]},  # F
    {"root": 48, "pad": [55, 60, 64, 67], "arp": [67, 72, 76, 79]},  # C
    {"root": 43, "pad": [55, 59, 62, 67], "arp": [67, 71, 74, 79]},  # G
]


def _env(n: int, a: float, r: float, sustain: float = 1.0) -> np.ndarray:
    t = np.arange(n) / SR
    e = np.minimum(1.0, t / max(a, 1e-4)) * sustain
    rel = np.clip((t - (n / SR - r)) / max(r, 1e-4), 0, 1)
    return e * (1 - rel) ** 2


def _lowpass(x: np.ndarray, cutoff: float, poles: int = 2) -> np.ndarray:
    """Cheap one-pole cascade via exponential smoothing in the frequency domain (zero-phase)."""
    n = len(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    h = 1 / (1 + (f / cutoff) ** (2 * poles)) ** 0.5
    return np.fft.irfft(np.fft.rfft(x, axis=0) * (h[:, None] if x.ndim == 2 else h), n=n, axis=0)


def _highpass(x: np.ndarray, cutoff: float) -> np.ndarray:
    n = len(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    h = 1 / (1 + (cutoff / np.maximum(f, 1e-3)) ** 4) ** 0.5
    return np.fft.irfft(np.fft.rfft(x, axis=0) * (h[:, None] if x.ndim == 2 else h), n=n, axis=0)


def _saw(freq: float, n: int, phase: float = 0.0, harmonics: int = 14) -> np.ndarray:
    t = np.arange(n) / SR
    out = np.zeros(n)
    for k in range(1, harmonics + 1):
        if freq * k > 12000:
            break
        out += np.sin(2 * np.pi * freq * k * t + phase * k) / k
    return out * 0.6


def _reverb(x: np.ndarray, seconds: float = 2.6, seed: int = 3) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n_ir = int(seconds * SR)
    t = np.arange(n_ir) / SR
    ir = rng.standard_normal((n_ir, 2)) * np.exp(-t / (seconds / 6.0))[:, None]
    ir = _lowpass(ir, 5200)
    ir[: int(0.012 * SR)] = 0  # pre-delay
    ir /= np.sqrt((ir**2).sum(axis=0, keepdims=True)) + 1e-9
    n = len(x) + n_ir
    size = 1 << int(np.ceil(np.log2(n)))
    y = np.fft.irfft(np.fft.rfft(x, size, axis=0) * np.fft.rfft(ir, size, axis=0), size, axis=0)
    return y[: len(x)]


def compose(out_path: str, duration: float, cues: list[dict], bpm: float = 104.0, seed: int = 7) -> dict:
    rng = np.random.default_rng(seed)
    beat = 60.0 / bpm
    bar = 4 * beat
    total = int((duration + 0.05) * SR)
    nbars = int(np.ceil(duration / bar)) + 1

    # ---- arrangement: map each bar to a section from the film cues (snapped to the nearest bar line)
    order = {"intro": 0, "groove": 1, "drop": 2, "break": 3, "outro": 4}
    section = ["intro"] * nbars
    marks = sorted(({"bar": int(round(c["t"] / bar)), "kind": c["kind"]} for c in cues if c["kind"] in order), key=lambda m: m["bar"])
    for m in marks:
        for b in range(max(0, m["bar"]), nbars):
            section[b] = m["kind"]
    drop_bar = next((m["bar"] for m in marks if m["kind"] == "drop"), None)
    groove_bar = next((m["bar"] for m in marks if m["kind"] == "groove"), None)

    L = np.zeros((total, 2))

    def add(sig: np.ndarray, start: float, gain: float = 1.0, pan: float = 0.0):
        s = int(start * SR)
        if s >= total or len(sig) == 0:
            return
        e = min(total, s + len(sig))
        seg = sig[: e - s]
        if seg.ndim == 1:
            lg, rg = np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4)
            L[s:e, 0] += seg * gain * lg * 1.41
            L[s:e, 1] += seg * gain * rg * 1.41
        else:
            L[s:e] += seg * gain

    pads = np.zeros((total, 2))
    arps = np.zeros((total, 2))

    # ---- pad: detuned saws per chord, brighter in the drop
    for b in range(nbars):
        ch = PROGRESSION[b % 4]
        sec = section[b]
        if sec is None:
            continue
        n = int(bar * SR) + int(0.8 * SR)
        st = int(b * bar * SR)
        if st >= total:
            break
        sig = np.zeros((n, 2))
        for note in ch["pad"]:
            f = midi_hz(note)
            for det, ch_idx in ((-0.06, 0), (0.06, 1)):
                sig[:, ch_idx] += _saw(f * 2 ** (det / 12), n, phase=rng.uniform(0, 6.28), harmonics=10)
        cutoff = {"intro": 700, "groove": 1300, "drop": 2600, "break": 1100, "outro": 900}[sec]
        sig = _lowpass(sig, cutoff) * _env(n, 0.35 if sec == "intro" else 0.08, 0.7)[:, None]
        lvl = {"intro": 0.16, "groove": 0.13, "drop": 0.12, "break": 0.15, "outro": 0.17}[sec]
        e = min(total, st + n)
        pads[st:e] += sig[: e - st] * lvl

    # ---- arp: plucked chord tones in 8ths (16ths in the drop), ping-pong echo
    def pluck(f: float, n: int) -> np.ndarray:
        t = np.arange(n) / SR
        tone = np.sin(2 * np.pi * f * t) + 0.35 * np.sin(4 * np.pi * f * t) + 0.12 * np.sin(6 * np.pi * f * t)
        return tone * np.exp(-t / 0.16) * np.minimum(1, t / 0.003)

    pattern = [0, 2, 1, 3, 2, 1, 3, 2]
    for b in range(nbars):
        sec = section[b]
        if sec in ("intro", "outro"):
            continue
        ch = PROGRESSION[b % 4]
        steps = 16 if sec == "drop" else 8
        for s in range(steps):
            t0 = b * bar + s * (bar / steps)
            if t0 >= duration:
                break
            note = ch["arp"][pattern[s % 8]] + (12 if (sec == "drop" and s % 4 == 3) else 0)
            sig = pluck(midi_hz(note), int(0.45 * SR))
            vel = 0.10 if s % 2 == 0 else 0.07
            st = int(t0 * SR)
            e = min(total, st + len(sig))
            pan = -0.35 if s % 2 == 0 else 0.35
            arps[st:e, 0] += sig[: e - st] * vel * (1 - pan) / 1.4
            arps[st:e, 1] += sig[: e - st] * vel * (1 + pan) / 1.4
    # ping-pong dotted-eighth echo
    d = int(0.75 * beat * SR)
    echo = np.zeros_like(arps)
    echo[d:, 0] += arps[:-d, 1] * 0.35
    echo[2 * d :, 1] += arps[: -2 * d, 0] * 0.22
    arps = _lowpass(arps + echo, 5200)

    # ---- sidechain pump (drop + groove): duck pads/bass on every beat
    pump = np.ones(total)
    for b in range(nbars):
        if section[b] not in ("drop", "groove"):
            continue
        depth = 0.55 if section[b] == "drop" else 0.3
        for k in range(4):
            st = int((b * bar + k * beat) * SR)
            n = int(beat * SR)
            if st >= total:
                break
            t = np.arange(min(n, total - st)) / SR
            pump[st : st + len(t)] = np.minimum(pump[st : st + len(t)], 1 - depth * np.exp(-t / 0.11))

    # ---- sub bass
    bass = np.zeros(total)
    for b in range(nbars):
        sec = section[b]
        if sec in ("intro", "break"):
            continue
        f = midi_hz(PROGRESSION[b % 4]["root"] - 12 if sec != "outro" else PROGRESSION[0]["root"] - 12)
        n = int(bar * SR)
        st = int(b * bar * SR)
        if st >= total:
            break
        t = np.arange(n) / SR
        sig = (np.sin(2 * np.pi * f * t) + 0.18 * np.sin(4 * np.pi * f * t)) * _env(n, 0.01, 0.15)
        e = min(total, st + n)
        bass[st:e] += sig[: e - st] * (0.26 if sec == "drop" else 0.2)

    music = (pads + np.stack([bass, bass], axis=1)) * pump[:, None] + arps

    # ---- drums
    def kick() -> np.ndarray:
        n = int(0.42 * SR)
        t = np.arange(n) / SR
        f = 46 + 110 * np.exp(-t / 0.035)
        ph = 2 * np.pi * np.cumsum(f) / SR
        return np.sin(ph) * np.exp(-t / 0.16) * 0.9

    def hat() -> np.ndarray:
        n = int(0.06 * SR)
        x = _highpass(rng.standard_normal(n), 7000)
        return x * np.exp(-np.arange(n) / SR / 0.012) * 0.6

    def clap() -> np.ndarray:
        n = int(0.25 * SR)
        x = rng.standard_normal(n)
        x = _highpass(_lowpass(x, 3500), 900)
        env = np.zeros(n)
        for k, off in enumerate((0.0, 0.011, 0.023)):
            s = int(off * SR)
            env[s:] += np.exp(-(np.arange(n - s)) / SR / (0.008 if k < 2 else 0.09))
        return x * env * 0.32

    K, H, C = kick(), hat(), clap()
    drums = np.zeros((total, 2))
    for b in range(nbars):
        sec = section[b]
        for k in range(4):
            t0 = b * bar + k * beat
            if t0 >= duration:
                break
            st = int(t0 * SR)

            def put(sig, gain, pan=0.0):
                e = min(total, st + len(sig))
                drums[st:e, 0] += sig[: e - st] * gain * (1 - pan)
                drums[st:e, 1] += sig[: e - st] * gain * (1 + pan)

            if sec == "drop" or (sec == "groove" and k in (0, 2)):
                put(K, 0.85 if sec == "drop" else 0.6)
            if sec == "drop" and k in (1, 3):
                put(C, 0.9)
            if sec in ("drop", "groove"):
                off = int(beat / 2 * SR)
                hs = st + off
                if hs < total:
                    e = min(total, hs + len(H))
                    drums[hs:e] += (H[: e - hs] * (0.5 if sec == "drop" else 0.35))[:, None]

    # ---- riser into the drop, impact on it
    fx = np.zeros((total, 2))
    if drop_bar is not None:
        hit_t = drop_bar * bar
        rise = 2 * bar
        n = int(rise * SR)
        st = int(max(0, hit_t - rise) * SR)
        if st < total:
            t = np.arange(n) / SR
            noise = rng.standard_normal((n, 2))
            sweep = np.zeros((n, 2))
            # 8 bands of rising brightness, crossfaded: a cheap time-varying filter
            for i, cut in enumerate((400, 700, 1200, 2000, 3200, 5000, 7500, 11000)):
                w = np.clip(1 - np.abs(t / rise * 7 - i), 0, 1)[:, None]
                sweep += _lowpass(noise, cut) * w
            sweep *= (t / rise)[:, None] ** 2 * 0.16
            e = min(total, st + n)
            fx[st:e] += sweep[: e - st]
        ist = int(hit_t * SR)
        if ist < total:
            n = int(2.2 * SR)
            t = np.arange(n) / SR
            boom = np.sin(2 * np.pi * (38 + 30 * np.exp(-t / 0.08)) * t) * np.exp(-t / 0.6) * 0.55
            sub = _lowpass(rng.standard_normal(n), 900) * np.exp(-t / 0.25) * 0.25
            hit = np.stack([boom + sub, boom + sub], axis=1)
            e = min(total, ist + n)
            fx[ist:e] += hit[: e - ist]
    if groove_bar is not None:
        st = int(groove_bar * bar * SR)
        if st < total:
            n = int(1.6 * SR)
            t = np.arange(n) / SR
            swell = _lowpass(rng.standard_normal((n, 2)), 2500) * np.exp(-t / 0.5)[:, None] * 0.08
            e = min(total, st + n)
            fx[st:e] += swell[: e - st]

    # ---- space + master
    wet = _reverb(pads * 0.6 + arps * 0.9 + fx * 0.4, 2.8)
    mix = music + drums + fx + wet * 0.42
    mix = _highpass(mix, 28)
    # gentle glue: soft saturation, then fade the tail and normalize to -1 dBFS peak
    mix = np.tanh(mix * 1.4) / 1.4
    fade = int(min(2.5, duration * 0.1) * SR)
    mix[-fade:] *= np.linspace(1, 0, fade)[:, None] ** 2
    fin = int(0.25 * SR)
    mix[:fin] *= np.linspace(0, 1, fin)[:, None]
    peak = np.max(np.abs(mix)) + 1e-9
    mix = mix / peak * 0.89
    sf.write(out_path, mix.astype(np.float32), SR)
    return {"path": out_path, "duration": total / SR, "bpm": bpm, "sections": section[:nbars]}
