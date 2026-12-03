"""Audio analysis: reading a file as mono, tempo, beat times and loudness per beat."""

from __future__ import annotations


def load_mono(path: str, target_sr: int | None = None):
    """(samples as float32 mono, sample rate), resampled linearly to target_sr when given."""
    import numpy as np
    import soundfile as sf

    audio, sr = sf.read(path, dtype="float32", always_2d=True)
    audio = audio.mean(axis=1)
    if target_sr and sr != target_sr:
        n = int(round(len(audio) * target_sr / sr))
        audio = np.interp(np.linspace(0, len(audio), n, endpoint=False), np.arange(len(audio)), audio).astype(np.float32)
        sr = target_sr
    return audio, sr


def beat_grid(audio, sr: int) -> tuple[float, list[float]]:
    import librosa
    import numpy as np

    tempo, frames = librosa.beat.beat_track(y=audio, sr=sr)
    t = float(np.atleast_1d(tempo)[0]) or 100.0
    times = [float(x) for x in librosa.frames_to_time(frames, sr=sr)]
    return t, times


def beat_energy(audio, sr: int, beats: list[float]) -> list[float]:
    """Loudness (RMS, dB) of each beat interval: the edit starts its drive act where the music lifts."""
    import numpy as np

    edges = [*beats, len(audio) / sr]
    out = []
    for a, b in zip(edges, edges[1:]):
        seg = audio[int(a * sr) : max(int(a * sr) + 1, int(b * sr))]
        out.append(round(float(20 * np.log10(np.sqrt(np.mean(seg.astype(np.float64) ** 2)) + 1e-6)), 2))
    return out


def group_words(tokens: list[str], stamps: list[float], end: float, offset: float = 0.0) -> list[dict]:
    """SentencePiece-style tokens -> words with times. A token starting with a space/▁ begins a new word."""
    words: list[dict] = []
    for i, (tok, ts) in enumerate(zip(tokens, stamps)):
        starts_word = tok.startswith((" ", "▁")) or not words
        piece = tok.replace("▁", " ").strip()
        if not piece:
            continue
        if starts_word:
            words.append({"word": piece, "start": float(ts) + offset, "end": float(ts) + offset})
        else:
            words[-1]["word"] += piece
        nxt = stamps[i + 1] if i + 1 < len(stamps) else end
        words[-1]["end"] = float(nxt) + offset
    return words
