"""Request bodies of the speech service (routes/speech.py). Engine, model and voice always come from the caller
(the user's settings); no defaults here."""

from pydantic import BaseModel


class SttReq(BaseModel):
    path: str
    provider: str
    model: str


class TtsReq(BaseModel):
    text: str
    out_path: str
    provider: str
    voice: str
    speed: float
    lang: str


class MusicReq(BaseModel):
    out_path: str
    duration: float
    cues: list[dict] = []
    bpm: float = 104.0
    seed: int = 7
    style: str = "clean"
    track: int = 0
