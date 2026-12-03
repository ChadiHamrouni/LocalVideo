"""localreel.config.json: every model name and tuning value, shared by the speech service and the AI service.

Found at LOCALREEL_CONFIG (the packaged app sets it), else at the project root next to sidecar/. User choices
(the Models and Settings pages) reach Python through the backend's settings; this file holds the engines' own setup.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

# sidecar/ai/core/config.py -> the project root is three folders up.
CONFIG_FILE = Path(os.environ.get("LOCALREEL_CONFIG") or Path(__file__).resolve().parents[3] / "localreel.config.json")


@lru_cache(maxsize=1)
def config() -> dict:
    if not CONFIG_FILE.exists():
        raise RuntimeError(f"LocalReel config not found: {CONFIG_FILE}")
    return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))


def ai() -> dict:
    return config()["ai"]


def speech() -> dict:
    return config()["speech"]


def defaults() -> dict:
    return config()["defaults"]
