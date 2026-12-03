"""Procedural launch-music composer (royalty-free, deterministic, numpy only).

Writes a modern minimal electronic bed whose arrangement follows the film:
  intro (pad) -> groove (arp, bass line, hats, half-time kick) -> drop (four-on-the-floor, claps, pump, lead hook)
  -> break (pad + arp) -> outro (resolving chords, long tail).
Each look has its own minor key (prompts/looks.json "key"); each section walks its own progression with voice-led
pads. Sections start exactly on their cue (a cut that the editor already placed on the beat) and the bar grid
restarts there. A drum fill leads into each drop, an impact and a crash land on it (no riser sweeps).
The sounds themselves are in helpers/synth.py.
"""
from __future__ import annotations

import numpy as np
import soundfile as sf

from .. import prompts
from .helpers.synth import (
    SR, bass_note, clap, crash, env, hat, highpass, kick, lead_tone, lowpass, midi_hz, note_midi, pluck, reverb, saw,
)

# ---- harmony: a natural-minor key per look; one chord per bar from a progression per section
MINOR = [0, 2, 3, 5, 7, 8, 10]
# Scale steps (0 = i, 2 = III, 3 = iv, 4 = v, 5 = VI, 6 = VII). Each section starts on its first chord.
# One set per track: a project asking for "a different track" moves to the next set and key (track 0 = the first).
PROG_SETS = [
    {
        "intro": [0, 5, 2, 6],  # i  VI III VII
        "groove": [0, 5, 2, 6],
        "drop": [5, 6, 2, 0],  # VI VII III i: the lift
        "break": [3, 5, 0, 6],  # iv VI i  VII
        "outro": [5, 6, 0, 0],  # resolves home
    },
    {
        "intro": [0, 3, 5, 6],  # i  iv VI VII
        "groove": [0, 3, 5, 6],
        "drop": [5, 2, 6, 0],  # VI III VII i
        "break": [3, 0, 5, 6],
        "outro": [3, 6, 0, 0],
    },
    {
        "intro": [0, 6, 5, 4],  # i  VII VI v: a descending line
        "groove": [0, 6, 5, 4],
        "drop": [5, 0, 6, 2],  # VI i VII III
        "break": [5, 3, 0, 6],
        "outro": [3, 4, 0, 0],
    },
    {
        "intro": [0, 2, 6, 5],  # i  III VII VI
        "groove": [0, 2, 6, 5],
        "drop": [3, 5, 6, 0],  # iv VI VII i
        "break": [5, 6, 3, 0],
        "outro": [5, 6, 0, 0],
    },
]
# Semitones from the look's key, per track (kept small so every track sits in the same register).
KEY_SHIFT = [0, 3, -2, 5, -4, 2]
SECTIONS = ("intro", "groove", "drop", "break", "outro")
# Lead rhythms (beat onsets within a bar); a 4-bar hook uses A B A C so it is memorable but not a loop.
RHYTHMS = [[0, 1.5, 2, 3], [0, 0.75, 1.5, 2.5, 3], [0.5, 1, 2, 3.5], [0, 2, 2.5, 3]]


def _note(tonic: int, step: int) -> int:
    return tonic + 12 * (step // 7) + MINOR[step % 7]


def _voicing(tonic: int, step: int, prev: list[int] | None) -> list[int]:
    """Triad on a scale step, placed around middle C as close as possible to the previous chord (smooth pads)."""
    pcs = sorted({_note(tonic, step + k) % 12 for k in (0, 2, 4)})
    cands = [sorted(base + ((pc - base) % 12) for pc in pcs) for base in range(52, 66)]
    if not prev:
        return min(cands, key=lambda v: abs(sum(v) / 3 - 62))
    return min(cands, key=lambda v: sum(min(abs(n - q) for q in prev) for n in v) + 0.3 * abs(sum(v) / 3 - 62))


def _chord(tonic: int, step: int, prev: list[int] | None) -> dict:
    v = _voicing(tonic, step, prev)
    root = _note(tonic, step) % 12 + 24  # bass register, folded into MIDI 28-39
    while root < 28:
        root += 12
    return {"step": step, "pad": v + [v[0] + 12], "arp": [v[0] + 12, v[1] + 12, v[2] + 12, v[0] + 24], "root": root + 12, "voicing": v}


def section_bars(duration: float, cues: list[dict], bar: float) -> list[tuple[float, str, int]]:
    """(start, section, index in section) for every bar. Sections start exactly on their cue (a cut, on the
    beat), and the bar grid restarts there, so each section opens on its first chord and downbeat."""
    marks = sorted(((max(0.0, float(c["t"])), c["kind"]) for c in cues if c["kind"] in SECTIONS), key=lambda m: m[0])
    if not marks or marks[0][0] > 0.01:
        marks.insert(0, (0.0, "intro"))
    out: list[tuple[float, str, int]] = []
    for j, (t0, kind) in enumerate(marks):
        t1 = marks[j + 1][0] if j + 1 < len(marks) else duration + bar
        k = 0
        while t0 + k * bar < t1 - 1e-3:
            out.append((t0 + k * bar, kind, k))
            k += 1
    return out


class Composer:
    """One track for one film: its key, bar grid and chords, then each part written over them and mixed."""

    def __init__(self, duration: float, cues: list[dict], bpm: float = 104.0, seed: int = 7, style: str = "clean", track: int = 0):
        looks = prompts.looks()
        self.duration, self.bpm, self.style = duration, bpm, style
        self.rng = np.random.default_rng(seed + track)
        self.progs = PROG_SETS[track % len(PROG_SETS)]
        self.beat = 60.0 / bpm
        self.bar = 4 * self.beat
        self.total = int((duration + 0.05) * SR)
        self.tonic = note_midi((looks.get(style) or looks["clean"]).key) + KEY_SHIFT[track % len(KEY_SHIFT)]
        self.bars = section_bars(duration, cues, self.bar)
        self.chords = self._chords()

    def _chords(self) -> list[dict]:
        """Each section walks its progression from its first bar; pads voice-led bar to bar."""
        chords: list[dict] = []
        prev = None
        for _t, sec, k in self.bars:
            prog = self.progs[sec]
            step = prog[min(k, len(prog) - 1)] if sec == "outro" else prog[k % len(prog)]
            ch = _chord(self.tonic, step, prev)
            prev = ch["voicing"]
            chords.append(ch)
        return chords

    def _span(self, t0: float, n: int) -> tuple[int, int]:
        st = min(self.total, max(0, int(t0 * SR)))
        return st, min(self.total, st + n)

    def pads(self) -> np.ndarray:
        """Detuned saws per chord, brighter in the drop."""
        pads = np.zeros((self.total, 2))
        for (t0, sec, _k), ch in zip(self.bars, self.chords):
            n = int(self.bar * SR) + int(0.8 * SR)
            st, e = self._span(t0, n)
            if st >= self.total:
                break
            sig = np.zeros((n, 2))
            for note in ch["pad"]:
                f = midi_hz(note)
                for det, ci in ((-0.06, 0), (0.06, 1)):
                    sig[:, ci] += saw(f * 2 ** (det / 12), n, phase=self.rng.uniform(0, 6.28), harmonics=10)
            cutoff = {"intro": 700, "groove": 1300, "drop": 2600, "break": 1100, "outro": 900}[sec]
            sig = lowpass(sig, cutoff) * env(n, 0.35 if sec == "intro" else 0.08, 0.7)[:, None]
            lvl = {"intro": 0.15, "groove": 0.12, "drop": 0.11, "break": 0.14, "outro": 0.16}[sec]
            pads[st:e] += sig[: e - st] * lvl
        return pads

    def arps(self) -> np.ndarray:
        """Plucked chord tones in 8ths (16ths in the drop)."""
        arps = np.zeros((self.total, 2))
        pattern = [0, 2, 1, 3, 2, 1, 3, 2]
        for (t0, sec, _k), ch in zip(self.bars, self.chords):
            if sec in ("intro", "outro"):
                continue
            steps = 16 if sec == "drop" else 8
            for s in range(steps):
                ts = t0 + s * (self.bar / steps)
                if ts >= self.duration:
                    break
                note = ch["arp"][pattern[s % 8]] + (12 if (sec == "drop" and s % 4 == 3) else 0)
                sig = pluck(midi_hz(note), int(0.45 * SR))
                vel = 0.09 if s % 2 == 0 else 0.06
                st, e = self._span(ts, len(sig))
                pan = -0.35 if s % 2 == 0 else 0.35
                arps[st:e, 0] += sig[: e - st] * vel * (1 - pan) / 1.4
                arps[st:e, 1] += sig[: e - st] * vel * (1 + pan) / 1.4
        return arps

    def lead(self) -> np.ndarray:
        """The hook of each drop: a 4-bar motif on chord tones, written once per drop and repeated."""
        lead = np.zeros((self.total, 2))
        scale = [_note(self.tonic + 12, s) for s in range(-3, 12)]  # lead register around the octave above the tonic
        motif: list[list[tuple[float, int]]] | None = None
        for (t0, sec, k), ch in zip(self.bars, self.chords):
            if sec != "drop":
                motif = None
                continue
            if motif is None or k % 4 == 0 and k >= 8:
                # (re)write the hook: start near the chord's top note, move stepwise, land on chord tones on beat 1
                motif, last = [], max(ch["voicing"]) + 12
                for j, r in enumerate((0, 1, 0, 2)):
                    notes = []
                    for on in RHYTHMS[(r + (j == 3) * 3) % len(RHYTHMS)]:
                        cands = [n for n in scale if abs(n - last) <= 4] or scale
                        last = int(self.rng.choice(cands))
                        notes.append((on, last))
                    motif.append(notes)
            tones = {n % 12 for n in ch["arp"]}
            for on, note in motif[k % 4]:
                if on == 0 and note % 12 not in tones:  # downbeats sit on the chord
                    note = min((n for n in scale if n % 12 in tones), key=lambda n: abs(n - note))
                ts = t0 + on * self.beat
                if ts >= self.duration:
                    break
                sig = lead_tone(midi_hz(note), int(0.9 * self.beat * SR))
                st, e = self._span(ts, len(sig))
                lead[st:e, 0] += sig[: e - st] * 0.05
                lead[st:e, 1] += sig[: e - st] * 0.045
        return lowpass(lead, 3200)

    def echo(self, x: np.ndarray) -> np.ndarray:
        """Ping-pong dotted-eighth echo."""
        d = int(0.75 * self.beat * SR)
        out = np.zeros_like(x)
        out[d:, 0] += x[:-d, 1] * 0.35
        out[2 * d :, 1] += x[: -2 * d, 0] * 0.22
        return lowpass(x + out, 5200)

    def pump(self) -> np.ndarray:
        """Sidechain gain (drop + groove): pads and bass duck on every beat."""
        pump = np.ones(self.total)
        for t0, sec, _k in self.bars:
            if sec not in ("drop", "groove"):
                continue
            depth = 0.55 if sec == "drop" else 0.3
            for q in range(4):
                st = int((t0 + q * self.beat) * SR)
                if st >= self.total:
                    break
                t = np.arange(min(int(self.beat * SR), self.total - st)) / SR
                pump[st : st + len(t)] = np.minimum(pump[st : st + len(t)], 1 - depth * np.exp(-t / 0.11))
        return pump

    def bass(self) -> np.ndarray:
        """Held roots in the intro/outro, a syncopated line (root, octave, root, fifth) in groove/drop."""
        bass = np.zeros(self.total)
        beat, bar = self.beat, self.bar
        for (t0, sec, k), ch in zip(self.bars, self.chords):
            if sec == "break" or (sec == "intro" and k < 2):
                continue
            root = ch["root"]
            if sec in ("groove", "drop"):
                for on, note in [(0, root), (1.5, root + 12), (2, root), (3.5, root + 7)]:
                    sig = bass_note(midi_hz(note), int(1.2 * beat * SR), 0.32 * beat * 2)
                    st, e = self._span(t0 + on * beat, len(sig))
                    bass[st:e] += sig[: e - st] * (0.24 if sec == "drop" else 0.19)
            else:
                sig = bass_note(midi_hz(root), int(bar * SR), bar)
                st, e = self._span(t0, len(sig))
                bass[st:e] += sig[: e - st] * 0.15
        return bass

    def drums(self) -> np.ndarray:
        """Kick, claps and hats by section, a fill into each drop, a crash on each groove/drop downbeat."""
        K, H, C, X = kick(), hat(self.rng), clap(self.rng), crash(self.rng)
        drums = np.zeros((self.total, 2))
        beat, bars = self.beat, self.bars

        def put(sig: np.ndarray, t: float, gain: float) -> None:
            st, e = self._span(t, len(sig))
            if st >= self.total:
                return
            drums[st:e] += (sig[: e - st] if sig.ndim == 2 else sig[: e - st, None]) * gain

        for i, (t0, sec, k) in enumerate(bars):
            nxt = bars[i + 1][1] if i + 1 < len(bars) else sec
            for q in range(4):
                tq = t0 + q * beat
                if tq >= self.duration:
                    break
                if sec == "drop" or (sec == "groove" and q in (0, 2)):
                    put(K, tq, 0.85 if sec == "drop" else 0.6)
                if sec == "drop" and q in (1, 3):
                    put(C, tq, 0.9)
                if sec in ("drop", "groove"):
                    put(H, tq + beat / 2, 0.5 if sec == "drop" else 0.35)
            # fill into a drop: the last beat of the bar before it, four rising 16th claps
            if nxt == "drop" and sec != "drop":
                for j in range(4):
                    put(C, t0 + 3 * beat + j * beat / 4, 0.35 + 0.15 * j)
            # crash on the first downbeat of groove/drop sections
            if k == 0 and sec in ("groove", "drop") and i > 0:
                put(X, t0, 1.0)
        return drums

    def fx(self) -> np.ndarray:
        """An impact on each drop (the drums' fill leads into it; no rising noise sweep: it read as a generic rocket
        sound in every film); a soft swell into the groove."""
        fx = np.zeros((self.total, 2))
        for i, (t0, sec, k) in enumerate(self.bars):
            if k != 0 or i == 0:
                continue
            if sec == "drop":
                n = int(2.2 * SR)
                t = np.arange(n) / SR
                boom = np.sin(2 * np.pi * (38 + 30 * np.exp(-t / 0.08)) * t) * np.exp(-t / 0.6) * 0.5
                sub = lowpass(self.rng.standard_normal(n), 900) * np.exp(-t / 0.25) * 0.22
                st, e = self._span(t0, n)
                fx[st:e] += np.stack([boom + sub, boom + sub], axis=1)[: e - st]
            elif sec == "groove":
                n = int(1.6 * SR)
                t = np.arange(n) / SR
                swell = lowpass(self.rng.standard_normal((n, 2)), 2500) * np.exp(-t / 0.5)[:, None] * 0.07
                st, e = self._span(t0, n)
                fx[st:e] += swell[: e - st]
        return fx

    def mix(self) -> np.ndarray:
        """Every part in the order the seeded generator draws for them (pads, lead, drums, fx), then space and master."""
        pads = self.pads()
        arps = self.echo(self.arps() + self.lead())
        bass = self.bass()
        music = (pads + np.stack([bass, bass], axis=1)) * self.pump()[:, None] + arps
        drums = self.drums()
        fx = self.fx()
        wet = reverb(pads * 0.6 + arps * 0.9 + fx * 0.4, 2.8)
        mix = music + drums + fx + wet * 0.42
        mix = highpass(mix, 28)
        mix = np.tanh(mix * 1.4) / 1.4  # gentle glue
        fade = int(min(2.5, self.duration * 0.1) * SR)
        mix[-fade:] *= np.linspace(1, 0, fade)[:, None] ** 2
        fin = int(0.25 * SR)
        mix[:fin] *= np.linspace(0, 1, fin)[:, None]
        return mix / (np.max(np.abs(mix)) + 1e-9) * 0.89

    def write(self, out_path: str) -> dict:
        sf.write(out_path, self.mix().astype(np.float32), SR)
        return {"path": out_path, "duration": self.total / SR, "bpm": self.bpm, "style": self.style,
                "sections": [f"{t:.2f}:{s}" for t, s, k in self.bars if k == 0]}
