"""Original music for each film with MusicGen (Meta; model in localreel.config.json `ai.musicgen`) on the CPU, plus the
track's real beat grid (librosa), so the edit is cut to the music actually generated.

MusicGen produces ~30 s per pass; longer films continue from the last 10 s of audio.
It runs in its own worker process (app.py musicgen-worker): its CPU threads don't fight CLIP and OCR
in the AI service, its ~3 GB of RAM is freed as soon as the track is written, and Cancel kills it.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

from ..core.config import ai as ai_config

from .. import prompts
from ..core.jobs import check_cancel, log, progress
from .helpers.audio import beat_energy, beat_grid

_MG = ai_config()["musicgen"]  # model, CPU threads, guidance (localreel.config.json)


class MusicGen:
    """A track for a film with MusicGen. `track()` runs in the AI service and starts a worker process; the worker
    (`app.py musicgen-worker` -> `worker()`) loads the model and composes with `compose_here()`."""

    model_id = _MG["model"]
    threads = int(_MG["threads"])
    _lock = threading.Lock()  # one generation at a time in the worker
    _loaded: dict = {}

    def track(self, look: str, seconds: float, out_path: str) -> dict:
        """A track for the look (its prompt in prompts/looks.json "music"): tempo folded into 70-180 bpm, beat times,
        per-beat energy and duration."""
        looks = prompts.looks()
        prompt = (looks.get(look) or looks["clean"]).music
        args = json.dumps({"prompt": prompt, "seconds": seconds, "out": out_path, "threads": self.threads})
        proc = subprocess.Popen(
            [sys.executable, "app.py", "musicgen-worker", args],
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
        r = json.loads(result[len("RESULT "):])
        # MusicGen follows a prompt's tempo loosely; the measured one is folded into a range a cut can follow.
        tempo = r["tempo"]
        while tempo < 70:
            tempo *= 2
        while tempo > 180:
            tempo /= 2
        return {**r, "bpm": round(tempo, 2)}

    @classmethod
    def _model(cls) -> dict:
        with cls._lock:
            if not cls._loaded:
                import torch
                from transformers import AutoProcessor, MusicgenForConditionalGeneration

                proc = AutoProcessor.from_pretrained(cls.model_id)
                model = MusicgenForConditionalGeneration.from_pretrained(cls.model_id)
                model.eval()
                cls._loaded.update(proc=proc, model=model, torch=torch, sr=model.config.audio_encoder.sampling_rate)
        return cls._loaded

    def compose_here(self, prompt: str, seconds: float, out_path: str) -> dict:
        """Write a track of at least `seconds` to out_path (in this process). Returns tempo, beat times and duration."""
        import numpy as np
        import soundfile as sf

        s = self._model()
        torch, proc, model, sr = s["torch"], s["proc"], s["model"], s["sr"]
        t0 = time.time()
        audio = np.zeros(0, dtype=np.float32)
        chunk = 30.0  # MusicGen's trained context
        while len(audio) / sr < seconds - 0.3:  # a pass that lands a few ms short is fine
            check_cancel()
            need = min(chunk, seconds - len(audio) / sr + 1.0)
            progress(f"Composing music with MusicGen ({len(audio) / sr:.0f}/{seconds:.0f}s)", 0.62 + 0.2 * (len(audio) / sr) / max(1.0, seconds))
            with self._lock, torch.no_grad():
                if len(audio) == 0:
                    inputs = proc(text=[prompt], padding=True, return_tensors="pt")
                    out = model.generate(**inputs, max_new_tokens=int(need * 50) + 4, do_sample=True, guidance_scale=float(_MG["guidanceScale"]))
                    audio = out[0, 0].cpu().numpy().astype(np.float32)
                else:
                    # Continue from the last 10 s so the piece flows instead of restarting.
                    tail = audio[-int(10 * sr):]
                    inputs = proc(audio=tail, sampling_rate=sr, text=[prompt], padding=True, return_tensors="pt")
                    out = model.generate(**inputs, max_new_tokens=int((need + 10) * 50) + 4, do_sample=True, guidance_scale=float(_MG["guidanceScale"]))
                    gen = out[0, 0].cpu().numpy().astype(np.float32)
                    audio = np.concatenate([audio, gen[len(tail):]])
        peak = float(np.max(np.abs(audio))) or 1.0
        audio = audio * (0.89 / peak)  # -1 dBFS
        sf.write(out_path, audio, sr)
        tempo, beats = beat_grid(audio, sr)
        log(f"MusicGen: {len(audio) / sr:.1f}s in {time.time() - t0:.0f}s, tempo {tempo:.0f} bpm, {len(beats)} beats", topic="music")
        return {"file": out_path, "duration": len(audio) / sr, "tempo": tempo, "beats": beats, "energy": beat_energy(audio, sr, beats)}


def worker(args_json: str) -> None:
    """The worker process (app.py musicgen-worker): composes one track and prints its result for MusicGen.track()."""
    args = json.loads(args_json)
    import torch

    torch.set_num_threads(int(args.get("threads", MusicGen.threads)))
    r = MusicGen().compose_here(args["prompt"], float(args["seconds"]), args["out"])
    print("RESULT " + json.dumps(r), flush=True)
