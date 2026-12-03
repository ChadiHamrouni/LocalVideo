"""The backend's structural vocabularies: transition lengths, each look's tempo, and the shot renderer's cameras,
text and type styles, picture frames and collage layouts. One source, the tables the renderer uses (src/backend:
GET /api/internal/vocab), fetched at first use and kept for the process (the AI service may start before the backend,
so never at import). What these options mean, and which suit a video, stays here in the AI service (prompts/)."""

from __future__ import annotations

from functools import lru_cache

from ..core import node


@lru_cache(maxsize=1)
def _vocab() -> dict:
    return node.get("/api/internal/vocab")


def transitions() -> dict[str, float | None]:
    """Transition id -> its length in seconds (None: the dissolve length from Settings)."""
    return _vocab()["transitions"]


def bpm(look: str) -> float:
    """The tempo the composer plays a look at (an unknown look plays as the renderer's default, clean)."""
    looks = _vocab()["looks"]
    return (looks.get(look) or looks["clean"])["bpm"]


def cameras() -> list[str]:
    return list(_vocab()["cameras"])


def text_styles() -> list[str]:
    return list(_vocab()["textStyles"])


def type_styles() -> list[str]:
    return list(_vocab()["typeStyles"])


def frames() -> list[str]:
    return list(_vocab()["frames"])


def collage_layouts() -> list[str]:
    return list(_vocab()["collageLayouts"])
