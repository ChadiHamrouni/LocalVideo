"""Speech service endpoints: speech recognition, text-to-speech, the music composer, and which engines exist."""

import time
from pathlib import Path

from fastapi import APIRouter, HTTPException

from ..media import music, speech
from ..media.helpers.loaded import loaded
from ..models.speech import MusicReq, SttReq, TtsReq

router = APIRouter()


def _timed(fn, *args) -> dict:
    t = time.time()
    try:
        out = fn(*args)
    except RuntimeError as e:  # a missing model file: say which, not just "Internal Server Error"
        raise HTTPException(500, str(e)) from e
    out["ms"] = int((time.time() - t) * 1000)
    return out


@router.get("/health")
def health():
    return {"ok": True, "loaded": loaded()}


@router.get("/providers")
def providers():
    return speech.providers()


@router.post("/stt")
def stt(req: SttReq):
    engine = speech.STT_ENGINES.get(req.provider)
    if not engine:
        raise HTTPException(400, f"unknown STT provider {req.provider}")
    if not Path(req.path).exists():
        raise HTTPException(404, f"no such file {req.path}")
    return _timed(engine.transcribe, req.model, req.path)


@router.post("/tts")
def tts(req: TtsReq):
    engine = speech.TTS_ENGINES.get(req.provider)
    if not engine:
        raise HTTPException(400, f"unknown TTS provider {req.provider}")
    if not req.text.strip():
        raise HTTPException(400, "empty text")
    return _timed(engine.speak, req.text, req.out_path, req.voice, req.speed, req.lang)


@router.post("/music")
def compose(req: MusicReq):
    Path(req.out_path).parent.mkdir(parents=True, exist_ok=True)
    return _timed(lambda: music.Composer(req.duration, req.cues, req.bpm, req.seed, req.style, req.track).write(req.out_path))
