"""Original music for each film with MusicGen (Meta, facebook/musicgen-small) on the CPU, plus the
track's real beat grid (librosa), so the edit is cut to the music actually generated.

MusicGen produces ~30 s per pass; longer films continue from the last 10 s of audio.
It runs in its own worker process (python -m ai.media.music_gen): its CPU threads don't fight the footage
classifier in the AI service, its ~3 GB of RAM is freed as soon as the track is written, and Cancel kills it.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

from .. import prompts
from ..core.jobs import check_cancel, log, progress

MODEL = "facebook/musicgen-small"
_lock = threading.Lock()
_state: dict = {}

# One prompt per look: genre, instrumentation, energy and tempo (MusicGen follows tempo loosely;
# the real tempo is measured afterwards).
PROMPTS = {k: v["music"] for k, v in prompts.looks().items()}


def _load():
    with _lock:
        if not _state:
            import torch
            from transformers import AutoProcessor, MusicgenForConditionalGeneration

            proc = AutoProcessor.from_pretrained(MODEL)
            model = MusicgenForConditionalGeneration.from_pretrained(MODEL)
            model.eval()
            _state.update(proc=proc, model=model, torch=torch, sr=model.config.audio_encoder.sampling_rate)
    return _state


MUSIC_THREADS = 10  # of 20 hardware threads; the AI service's classifier keeps 6


def generate(prompt: str, seconds: float, out_path: str) -> dict:
    """Compose in a worker process. Returns tempo, beat times and duration."""
    args = json.dumps({"prompt": prompt, "seconds": seconds, "out": out_path, "threads": MUSIC_THREADS})
    proc = subprocess.Popen(
        [sys.executable, "-m", "ai.media.music_gen", args],
        cwd=str(Path(__file__).resolve().parents[2]),  # sidecar/
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=0x08000000 if sys.platform == "win32" else 0,
    )
    lines: list[str] = []
    reader = threading.Thread(target=lambda: lines.extend(proc.stdout), daemon=True)  # type: ignore[arg-type]
    reader.start()
    t0 = time.time()
    try:
        while proc.poll() is None:
            check_cancel()
            progress(f"Music: composing with MusicGen ({time.time() - t0:.0f}s)", 0.3)
            time.sleep(2)
    except BaseException:
        proc.kill()
        raise
    reader.join(5)
    result = next((l for l in reversed(lines) if l.startswith("RESULT ")), None)
    if proc.returncode != 0 or not result:
        raise RuntimeError("MusicGen worker failed: " + "".join(lines[-6:])[-400:])
    return json.loads(result[len("RESULT "):])


def _generate_here(prompt: str, seconds: float, out_path: str) -> dict:
    """Write a track of at least `seconds` to out_path. Returns tempo, beat times and duration."""
    import numpy as np
    import soundfile as sf

    s = _load()
    torch, proc, model, sr = s["torch"], s["proc"], s["model"], s["sr"]
    t0 = time.time()
    audio = np.zeros(0, dtype=np.float32)
    chunk = 30.0  # MusicGen's trained context
    while len(audio) / sr < seconds - 0.3:  # a pass that lands a few ms short is fine
        check_cancel()
        need = min(chunk, seconds - len(audio) / sr + 1.0)
        progress(f"Composing music with MusicGen ({len(audio) / sr:.0f}/{seconds:.0f}s)", 0.62 + 0.2 * (len(audio) / sr) / max(1.0, seconds))
        with _lock, torch.no_grad():
            if len(audio) == 0:
                inputs = proc(text=[prompt], padding=True, return_tensors="pt")
                out = model.generate(**inputs, max_new_tokens=int(need * 50) + 4, do_sample=True, guidance_scale=3.0)
                audio = out[0, 0].cpu().numpy().astype(np.float32)
            else:
                # Continue from the last 10 s so the piece flows instead of restarting.
                tail = audio[-int(10 * sr):]
                inputs = proc(audio=tail, sampling_rate=sr, text=[prompt], padding=True, return_tensors="pt")
                out = model.generate(**inputs, max_new_tokens=int((need + 10) * 50) + 4, do_sample=True, guidance_scale=3.0)
                gen = out[0, 0].cpu().numpy().astype(np.float32)
                audio = np.concatenate([audio, gen[len(tail):]])
    peak = float(np.max(np.abs(audio))) or 1.0
    audio = audio * (0.89 / peak)  # -1 dBFS
    sf.write(out_path, audio, sr)
    tempo, beats = _beats(audio, sr)
    log(f"MusicGen: {len(audio) / sr:.1f}s in {time.time() - t0:.0f}s, tempo {tempo:.0f} bpm, {len(beats)} beats", topic="music")
    return {"file": out_path, "duration": len(audio) / sr, "tempo": tempo, "beats": beats, "energy": _beat_energy(audio, sr, beats)}


def _beats(audio, sr: int) -> tuple[float, list[float]]:
    import librosa
    import numpy as np

    tempo, frames = librosa.beat.beat_track(y=audio, sr=sr)
    t = float(np.atleast_1d(tempo)[0]) or 100.0
    times = [float(x) for x in librosa.frames_to_time(frames, sr=sr)]
    return t, times


def _beat_energy(audio, sr: int, beats: list[float]) -> list[float]:
    """Loudness (RMS, dB) of each beat interval: the edit starts its drive act where the music lifts."""
    import numpy as np

    edges = [*beats, len(audio) / sr]
    out = []
    for a, b in zip(edges, edges[1:]):
        seg = audio[int(a * sr) : max(int(a * sr) + 1, int(b * sr))]
        out.append(round(float(20 * np.log10(np.sqrt(np.mean(seg.astype(np.float64) ** 2)) + 1e-6)), 2))
    return out


if __name__ == "__main__":  # worker process entry point
    _args = json.loads(sys.argv[1])
    import torch

    torch.set_num_threads(int(_args.get("threads", MUSIC_THREADS)))
    _r = _generate_here(_args["prompt"], float(_args["seconds"]), _args["out"])
    print("RESULT " + json.dumps(_r), flush=True)
