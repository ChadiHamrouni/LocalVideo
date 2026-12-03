"""Client for the Node backend, which owns projects, block schemas, voice-over and rendering.

The AI service never writes project files itself: it reads state and commits changes through this API,
so the UI, validation and voice timing stay consistent no matter who made the edit.
"""

from __future__ import annotations

import os
import time
from typing import Any

import httpx

from ..models.project import Project
from .helpers.http import NodeError, json_or_raise

BASE = os.environ.get("LOCALREEL_BACKEND", "http://127.0.0.1:8790")
# Renders and review passes can take minutes, so reads have no timeout.
_client = httpx.Client(base_url=BASE, timeout=httpx.Timeout(30.0, read=None))


def get(path: str) -> Any:
    return json_or_raise(_client.get(path))


def post(path: str, body: Any = None) -> Any:
    return json_or_raise(_client.post(path, json=body if body is not None else {}))


def patch(path: str, body: Any) -> Any:
    return json_or_raise(_client.patch(path, json=body))


def put(path: str, body: Any) -> Any:
    return json_or_raise(_client.put(path, json=body))


def delete(path: str) -> Any:
    return json_or_raise(_client.delete(path))


# ---------------------------------------------------------------- typed helpers
def project(pid: str) -> Project:
    return get(f"/api/projects/{pid}")["project"]


def recent_designs(exclude: str | None = None) -> list[str]:
    """Design presets of the most recently created videos, newest first (so a new one can differ)."""
    ps = sorted((p for p in get("/api/projects") if p["id"] != exclude), key=lambda p: -p.get("createdAt", 0))
    return [d for d in ((p.get("theme") or {}).get("design") for p in ps) if d]


def settings() -> dict:
    return get("/api/settings")["settings"]


def save_settings(patch_: dict) -> dict:
    return put("/api/settings", patch_)["settings"]


_blocks: tuple[float, list[dict]] = (0.0, [])


def blocks() -> list[dict]:
    """Block catalog with JSON Schemas (cached briefly; it only changes when Node restarts)."""
    global _blocks
    if time.time() - _blocks[0] > 60 or not _blocks[1]:
        _blocks = (time.time(), get("/api/internal/blocks"))
    return _blocks[1]


def block(block_id: str) -> dict:
    for b in blocks():
        if b["id"] == block_id:
            return b
    raise NodeError(f"unknown template {block_id}")


def check_props(pid: str, block_id: str, props: Any) -> dict:
    return post(f"/api/internal/blocks/{block_id}/check", {"projectId": pid, "props": props})


def patch_project(pid: str, **body: Any) -> Project:
    return patch(f"/api/projects/{pid}", body)


def patch_scene(pid: str, sid: str, body: dict) -> Project:
    return patch(f"/api/projects/{pid}/scenes/{sid}", body)


def add_scene(pid: str, body: dict) -> Project:
    return post(f"/api/projects/{pid}/scenes", body)


def delete_scene(pid: str, sid: str) -> Project:
    return delete(f"/api/projects/{pid}/scenes/{sid}")


def reorder(pid: str, order: list[str]) -> Project:
    return post(f"/api/projects/{pid}/scenes/reorder", {"order": order})


def voice(pid: str) -> dict:
    return post(f"/api/internal/projects/{pid}/voice")


def tts(pid: str, texts: list[str]) -> list:
    """Pre-record narration lines (cached by text + voice; assembly reuses them)."""
    return post(f"/api/internal/projects/{pid}/tts", {"texts": texts})


def prerender(pid: str) -> dict:
    """Start rendering the shots in the background (Export then only has to mix)."""
    return post(f"/api/internal/projects/{pid}/prerender")


def music(pid: str) -> dict:
    return post(f"/api/internal/projects/{pid}/music")


def review(pid: str, vision: bool = True, scenes: list[str] | None = None) -> dict:
    """Review the video (or only `scenes`): renders the scenes and checks their frames; `vision` also asks the
    vision model about the frames the fast checks flagged."""
    return post(f"/api/internal/projects/{pid}/review", {"vision": vision, **({"scenes": scenes} if scenes else {})})


def render(pid: str) -> dict:
    return post(f"/api/internal/projects/{pid}/render")


_paths: dict = {}


def asset_path(pid: str, rel: str) -> str:
    """Absolute path of a project file (Node owns the data folder)."""
    if not _paths:
        _paths.update(get("/api/internal/paths"))
    import os

    return os.path.join(_paths["projects"], pid, rel)


def voices() -> dict:
    return get("/api/internal/voices")
