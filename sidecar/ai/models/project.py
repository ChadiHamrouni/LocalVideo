"""A project as Node stores and serves it (src/backend/model.ts: Project, Brief, Theme, Asset, Scene), described once for
the AI service. Node owns the data and validates every write; the AI service reads it as the JSON Node sends and commits
changes through the Node API (core/node.py), so these are typed views of that JSON (TypedDicts), not a second copy that
could drift from what is stored. Fields Node fills with a default are always present."""

from __future__ import annotations

from typing import Any, Literal

# typing_extensions: Pydantic validates these inside models (models/scene.py) and needs its TypedDict before Python 3.12;
# NotRequired is in typing only from 3.11 (the service supports 3.10).
from typing_extensions import NotRequired, TypedDict


class Brief(TypedDict):
    direction: str  # how this video goes, written from the user's request (brief step)
    request: str  # the user's own words: the source of every fact
    product: str  # the subject
    description: str
    features: list[str]
    audience: str
    tone: str
    cta: str  # only the user's own call to action, word for word ("" when none)
    url: str
    durationSec: int
    voiceover: bool


class Theme(TypedDict):
    background: str
    surface: str
    text: str
    muted: str
    primary: str
    accent: str
    font: str
    monoFont: str
    glow: float
    look: str  # pace, camera and grade (prompts/looks.json)
    design: str  # the visual system (context/designs.py)
    mode: Literal["dark", "light"]


class Asset(TypedDict):
    id: str
    file: str  # relative to the project folder
    kind: Literal["image", "video"]
    width: NotRequired[float]
    height: NotRequired[float]
    caption: str  # what the vision model saw on import
    category: str  # photo, screenshot, ui, logo... (vision model, on import)
    credit: str
    source: str
    license: str
    hasAudio: bool


class Issue(TypedDict):
    source: Literal["validator", "check", "frames", "vision", "audio"]
    severity: Literal["info", "warning", "error"]
    message: str


class Scene(TypedDict):
    id: str
    purpose: str  # what the beat does (prompts/purposes.json)
    message: str  # the one point it makes
    visual: str  # the picture the director imagined for it
    block: str  # template id ("hf": a library animation, props {item, values})
    props: dict[str, Any]
    narration: str
    audio: NotRequired[dict[str, Any]]  # the voiced line (file, duration, words)
    duration: float
    transition: str  # how it enters (context/vocab.py transitions)
    issues: list[Issue]
    locked: bool
    hold: float
    voSpill: bool


class Beat(TypedDict):
    """One beat of a plan (planner.py): what a scene is about, before it is written. A Scene is one too."""
    purpose: str
    message: str
    visual: str


class Project(TypedDict):
    id: str
    name: str
    createdAt: float
    updatedAt: float
    aspect: Literal["16:9", "9:16", "1:1"]
    brief: Brief
    theme: Theme
    assets: list[Asset]
    scenes: list[Scene]
    status: Literal["draft", "planning", "voicing", "ready", "rendering", "error"]
    lastRender: NotRequired[dict[str, Any]]
    audioStyle: Literal["plain", "film"]  # film: a music-cut film with its own sound design
    musicTrack: NotRequired[dict[str, Any]]  # a track made for this cut: {file, bpm, offset}
    musicVariant: int
    narrator: NotRequired[dict[str, Any]]  # {voice, speed} for this project
    chat: list[dict[str, Any]]
