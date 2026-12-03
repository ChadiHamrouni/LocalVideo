"""Speech engines: speech recognition (STT) and text-to-speech (TTS), one class per engine behind one interface
(`transcribe(model_id, path)`, `speak(text, out_path, voice, speed, lang)`).

Models load lazily on first use and stay cached, so the backend can switch models per request (settings drive it).
Engines, models, voices and tuning come from localreel.config.json `speech`; engine, model and voice for each call
come from the caller (the user's settings).
"""

import os
from pathlib import Path

import numpy as np
import soundfile as sf

from ..core.config import speech as speech_config
from .helpers.audio import group_words, load_mono
from .helpers.loaded import cached

# sidecar/models unless the packaged app points elsewhere (sidecar/ai/media/speech.py -> sidecar is two folders up).
MODELS_DIR = Path(os.environ.get("LOCALREEL_MODELS") or Path(__file__).resolve().parents[2] / "models")
STT = speech_config()["stt"]
TTS = speech_config()["tts"]


def _write(out_path: str, audio: np.ndarray, sr: int) -> dict:
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    sf.write(out_path, audio, sr)
    return {"path": out_path, "duration": len(audio) / sr, "sample_rate": sr}


# ---------------------------------------------------------------- STT
class OnnxStt:
    """onnx-asr models (Parakeet and others): words with times; long audio goes through voice-activity segments."""

    def transcribe(self, model_id: str, path: str) -> dict:
        import onnx_asr

        quant = STT["parakeet-onnx"].get("quantization") if "parakeet" in model_id else None  # int8: ~4x smaller, faster on CPU
        model = cached(f"stt:{model_id}", lambda: onnx_asr.load_model(model_id, quantization=quant))
        audio, sr = load_mono(path, 16000)
        duration = len(audio) / sr
        ts_model = model.with_timestamps()  # type: ignore[attr-defined]

        def recognize(chunk: np.ndarray, offset: float):
            r = ts_model.recognize(chunk, sample_rate=16000)
            toks = list(getattr(r, "tokens", None) or [])
            stamps = list(getattr(r, "timestamps", None) or [])
            words = group_words(toks, stamps, len(chunk) / 16000, offset) if toks and len(toks) == len(stamps) else []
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


STT_ENGINES = {"parakeet-onnx": OnnxStt(), "onnx-asr": OnnxStt()}


# ---------------------------------------------------------------- TTS
class KokoroTts:
    """Kokoro (ONNX): its model files are downloaded by `app.py download-models`."""

    id = "kokoro-onnx"

    @staticmethod
    def _load():
        from kokoro_onnx import Kokoro

        files = TTS["kokoro-onnx"]["files"]
        onnx, voices = MODELS_DIR / files["model"], MODELS_DIR / files["voices"]
        if not onnx.exists() or not voices.exists():
            raise RuntimeError(f"Kokoro model files missing in {MODELS_DIR}. Run: uv run python app.py download-models")
        return Kokoro(str(onnx), str(voices))

    def speak(self, text: str, out_path: str, voice: str, speed: float, lang: str) -> dict:
        k = cached("tts:kokoro", self._load)
        audio, sr = k.create(text, voice=voice, speed=speed, lang=lang)  # type: ignore[attr-defined]
        return _write(out_path, audio, sr)

    def voices(self) -> list[str]:
        try:
            return sorted(cached("tts:kokoro", self._load).get_voices())  # type: ignore[attr-defined]
        except Exception:
            return []


class PocketTts:
    """Kyutai Pocket TTS: natural, CPU-only, ~realtime. `voice` is a preset name or a path to a reference .wav you
    have the rights to (cloning needs the gated kyutai/pocket-tts weights)."""

    id = "pocket-tts"
    presets = [tuple(v) for v in TTS["pocket-tts"]["voices"]]  # (id, label)

    def speak(self, text: str, out_path: str, voice: str, speed: float, lang: str) -> dict:
        import torch
        from pocket_tts import TTSModel

        threads = TTS["pocket-tts"].get("threads", "auto")
        torch.set_num_threads(max(2, (os.cpu_count() or 4) // 2) if threads == "auto" else int(threads))
        model = cached("tts:pocket", TTSModel.load_model)
        state = cached(f"tts:pocket-voice:{voice}", lambda: model.get_state_for_audio_prompt(voice))  # type: ignore[attr-defined]
        audio = model.generate_audio(state, text).numpy()  # type: ignore[attr-defined]
        sr = model.sample_rate  # type: ignore[attr-defined]
        # Trim leading/trailing near-silence so scene timing stays tight.
        idx = np.where(np.abs(audio) > 0.01)[0]
        if len(idx):
            audio = audio[max(0, idx[0] - int(0.05 * sr)) : min(len(audio), idx[-1] + int(0.12 * sr))]
        return _write(out_path, audio, sr)

    def voices(self) -> list[str]:
        return [v for v, _ in self.presets]


TTS_ENGINES = {"kokoro-onnx": KokoroTts(), "pocket-tts": PocketTts()}


def providers() -> dict:
    """The engines the Models page offers, with their models, voices and languages."""
    pocket, kokoro = TTS_ENGINES["pocket-tts"], TTS_ENGINES["kokoro-onnx"]
    return {
        "stt": [{"id": pid, "label": c["label"], "models": c["models"]} for pid, c in STT.items() if pid in STT_ENGINES],
        "tts": [
            {
                "id": "pocket-tts",
                "label": TTS["pocket-tts"]["label"],
                "voices": pocket.voices(),
                "voiceLabels": dict(PocketTts.presets),
                "langs": TTS["pocket-tts"]["langs"],
            },
            {
                "id": "kokoro-onnx",
                "label": TTS["kokoro-onnx"]["label"],
                "voices": kokoro.voices(),
                "langs": TTS["kokoro-onnx"]["langs"],
            },
        ],
    }
