"""LocalReel speech sidecar.

Pluggable STT / TTS providers behind a tiny HTTP API. Models load lazily on first use
and stay cached, so the backend can switch models per request (settings drive it).

    uv run uvicorn app:app --host 127.0.0.1 --port 8765
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Callable

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import numpy as np
import soundfile as sf
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

HERE = Path(__file__).parent
MODELS_DIR = Path(os.environ.get("LOCALREEL_MODELS", HERE / "models"))
ASR_QUANT = os.environ.get("LOCALREEL_ASR_QUANT", "int8")  # int8 = ~4x smaller, faster on CPU

app = FastAPI(title="LocalReel sidecar")
_lock = threading.Lock()
_cache: dict[str, object] = {}


def cached(key: str, factory: Callable[[], object]):
    with _lock:
        if key not in _cache:
            t = time.time()
            _cache[key] = factory()
            print(f"[sidecar] loaded {key} in {time.time() - t:.1f}s", flush=True)
        return _cache[key]


# ---------------------------------------------------------------- audio utils
def load_mono(path: str, target_sr: int | None = None) -> tuple[np.ndarray, int]:
    audio, sr = sf.read(path, dtype="float32", always_2d=True)
    audio = audio.mean(axis=1)
    if target_sr and sr != target_sr:
        n = int(round(len(audio) * target_sr / sr))
        audio = np.interp(np.linspace(0, len(audio), n, endpoint=False), np.arange(len(audio)), audio).astype(np.float32)
        sr = target_sr
    return audio, sr


# ---------------------------------------------------------------- STT
STT_MODELS = [
    {"id": "nemo-parakeet-tdt-0.6b-v3", "label": "Parakeet TDT 0.6B v3 (25 EU languages, fastest)"},
    {"id": "nemo-parakeet-tdt-0.6b-v2", "label": "Parakeet TDT 0.6B v2 (English, very accurate)"},
    {"id": "nemo-canary-1b-v2", "label": "Canary 1B v2 (multilingual, slower)"},
    {"id": "whisper-base", "label": "Whisper base (99 languages, baseline)"},
]


def _group_words(tokens: list[str], stamps: list[float], end: float, offset: float = 0.0) -> list[dict]:
    """SentencePiece-style tokens -> words. A token starting with a space/▁ begins a new word."""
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


def stt_onnx_asr(model_id: str, path: str) -> dict:
    import onnx_asr

    model = cached(f"stt:{model_id}", lambda: onnx_asr.load_model(model_id, quantization=ASR_QUANT if "parakeet" in model_id else None))
    audio, sr = load_mono(path, 16000)
    duration = len(audio) / sr
    ts_model = model.with_timestamps()  # type: ignore[attr-defined]

    def recognize(chunk: np.ndarray, offset: float):
        r = ts_model.recognize(chunk, sample_rate=16000)
        toks = list(getattr(r, "tokens", None) or [])
        stamps = list(getattr(r, "timestamps", None) or [])
        words = _group_words(toks, stamps, len(chunk) / 16000, offset) if toks and len(toks) == len(stamps) else []
        return r.text, words

    if duration <= 25:
        text, words = recognize(audio, 0.0)
        return {"text": text.strip(), "words": words, "duration": duration}

    # Long audio: voice-activity segments, then timestamps inside each segment.
    vad = cached("vad:silero", lambda: onnx_asr.load_vad("silero"))
    seg_model = model.with_vad(vad)  # type: ignore[attr-defined]
    texts, words = [], []
    for seg in seg_model.recognize(audio, sample_rate=16000):
        a, b = int(seg.start * 16000), int(seg.end * 16000)
        t, w = recognize(audio[a:b], float(seg.start))
        texts.append(t.strip())
        words.extend(w)
    return {"text": " ".join(x for x in texts if x), "words": words, "duration": duration}


STT_PROVIDERS = {"parakeet-onnx": stt_onnx_asr, "onnx-asr": stt_onnx_asr}


# ---------------------------------------------------------------- TTS
def _kokoro():
    from kokoro_onnx import Kokoro

    onnx, voices = MODELS_DIR / "kokoro-v1.0.onnx", MODELS_DIR / "voices-v1.0.bin"
    if not onnx.exists() or not voices.exists():
        raise HTTPException(500, f"Kokoro model files missing in {MODELS_DIR}. Run: uv run python download_models.py")
    return Kokoro(str(onnx), str(voices))


def tts_kokoro(text: str, out_path: str, voice: str, speed: float, lang: str) -> dict:
    k = cached("tts:kokoro", _kokoro)
    audio, sr = k.create(text, voice=voice, speed=speed, lang=lang)  # type: ignore[attr-defined]
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    sf.write(out_path, audio, sr)
    return {"path": out_path, "duration": len(audio) / sr, "sample_rate": sr}


POCKET_VOICES = [
    # (id, label) - expressive/natural female voices first
    ("alba", "Alba - casual, warm (female)"),
    ("cosette", "Cosette - expressive (female)"),
    ("caro_davy", "Caro - narrator (female)"),
    ("eve", "Eve (female)"),
    ("jane", "Jane (female)"),
    ("anna", "Anna (female)"),
    ("mary", "Mary (female)"),
    ("marius", "Marius (male)"),
    ("jean", "Jean (male)"),
    ("george", "George (male)"),
    ("bill_boerst", "Bill - narrator (male)"),
]


def tts_pocket(text: str, out_path: str, voice: str, speed: float, lang: str) -> dict:
    """Kyutai Pocket TTS: natural, CPU-only, ~realtime. `voice` is a preset name or a path to a
    reference .wav you have the rights to (cloning needs the gated kyutai/pocket-tts weights)."""
    import torch
    from pocket_tts import TTSModel

    torch.set_num_threads(max(2, (os.cpu_count() or 4) // 2))
    model = cached("tts:pocket", TTSModel.load_model)
    state = cached(f"tts:pocket-voice:{voice}", lambda: model.get_state_for_audio_prompt(voice))  # type: ignore[attr-defined]
    audio = model.generate_audio(state, text).numpy()  # type: ignore[attr-defined]
    sr = model.sample_rate  # type: ignore[attr-defined]
    # Trim leading/trailing near-silence so scene timing stays tight.
    idx = np.where(np.abs(audio) > 0.01)[0]
    if len(idx):
        audio = audio[max(0, idx[0] - int(0.05 * sr)) : min(len(audio), idx[-1] + int(0.12 * sr))]
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    sf.write(out_path, audio, sr)
    return {"path": out_path, "duration": len(audio) / sr, "sample_rate": sr}


TTS_PROVIDERS = {"kokoro-onnx": tts_kokoro, "pocket-tts": tts_pocket}


# ---------------------------------------------------------------- API
class SttReq(BaseModel):
    path: str
    provider: str = "parakeet-onnx"
    model: str = "nemo-parakeet-tdt-0.6b-v3"


class TtsReq(BaseModel):
    text: str
    out_path: str
    provider: str = "kokoro-onnx"
    voice: str = "af_heart"
    speed: float = 1.0
    lang: str = "en-us"


class MusicReq(BaseModel):
    out_path: str
    duration: float
    cues: list[dict] = []
    bpm: float = 104.0
    seed: int = 7


@app.post("/music")
def music(req: MusicReq):
    from music import compose

    t = time.time()
    Path(req.out_path).parent.mkdir(parents=True, exist_ok=True)
    out = compose(req.out_path, req.duration, req.cues, req.bpm, req.seed)
    out["ms"] = int((time.time() - t) * 1000)
    return out


@app.get("/health")
def health():
    return {"ok": True, "loaded": sorted(_cache.keys())}


@app.get("/providers")
def providers():
    voices: list[str] = []
    try:
        voices = sorted(cached("tts:kokoro", _kokoro).get_voices())  # type: ignore[attr-defined]
    except Exception:
        pass
    return {
        "stt": [{"id": "parakeet-onnx", "label": "onnx-asr (Parakeet / Canary / Whisper)", "models": STT_MODELS}],
        "tts": [
            {
                "id": "pocket-tts",
                "label": "Kyutai Pocket TTS (most natural, CPU)",
                "voices": [v for v, _ in POCKET_VOICES],
                "voiceLabels": dict(POCKET_VOICES),
                "langs": ["en"],
            },
            {
                "id": "kokoro-onnx",
                "label": "Kokoro 82M",
                "voices": voices,
                "langs": ["en-us", "en-gb", "fr-fr", "es", "it", "pt-br", "hi", "ja", "cmn"],
            }
        ],
    }


@app.post("/stt")
def stt(req: SttReq):
    fn = STT_PROVIDERS.get(req.provider)
    if not fn:
        raise HTTPException(400, f"unknown STT provider {req.provider}")
    if not Path(req.path).exists():
        raise HTTPException(404, f"no such file {req.path}")
    t = time.time()
    out = fn(req.model, req.path)
    out["ms"] = int((time.time() - t) * 1000)
    return out


@app.post("/tts")
def tts(req: TtsReq):
    fn = TTS_PROVIDERS.get(req.provider)
    if not fn:
        raise HTTPException(400, f"unknown TTS provider {req.provider}")
    if not req.text.strip():
        raise HTTPException(400, "empty text")
    t = time.time()
    out = fn(req.text, req.out_path, req.voice, req.speed, req.lang)
    out["ms"] = int((time.time() - t) * 1000)
    return out
