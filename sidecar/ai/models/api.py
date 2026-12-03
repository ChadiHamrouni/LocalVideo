"""Request bodies of the AI service (routes/agents.py and routes/vision.py)."""

from typing import Optional

from pydantic import BaseModel


class BriefReq(BaseModel):
    prompt: str
    durationSec: int = 30


class JobReq(BaseModel):
    projectId: str
    sceneId: Optional[str] = None
    instruction: Optional[str] = None
    block: Optional[str] = None


class ReviewReq(BaseModel):
    image: str
    message: str


class DescribeReq(BaseModel):
    image: str
    product: str = ""


class FrameShot(BaseModel):
    t: float
    path: str


class SceneFrames(BaseModel):
    id: str
    frames: list[FrameShot]
    settled: float
    until: float
    text: str = ""
    holds: bool = False  # a closing card or the last scene: holding still is intended


class FramesReq(BaseModel):
    scenes: list[SceneFrames]


class LookFrame(BaseModel):
    id: str
    path: str


class LookReq(BaseModel):
    projectId: str
    scenes: list[str] = []
    frames: Optional[list[LookFrame]] = None


class ClipReq(BaseModel):
    texts: list[str] = []
    images: list[str] = []
