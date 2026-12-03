"""Hitting the target length: code measures the voiced video and asks for longer or shorter lines with word
targets (small models are poor at durations); a video without a voice-over shares the length evenly."""

from __future__ import annotations

from urllib.parse import quote

from .. import prompts
from ..context.facts import SPOKEN_WPS
from ..context.helpers.text import word_count
from ..core import node
from ..core.jobs import check_cancel, log, progress
from .helpers.director import (
    item_word_cap, total_duration,
)
from .writer import SceneWriter


def fit_length(pid: str, secs: int) -> float:
    """Small models are poor at hitting a duration, so code measures the voiced result and spreads the
    deficit (or excess) over the voice-over lines with explicit word targets. One correction pass."""
    p = node.project(pid)
    if not p["brief"].get("voiceover", True):
        return retime(pid, secs)
    total = total_duration(p)
    if abs(total - secs) <= secs * 0.1 or not p["scenes"]:
        return total
    longer = total < secs
    caps = {s["id"]: item_word_cap(node.get(f"/api/internal/registry/item/{quote(s['props']['item'])}")) for s in p["scenes"] if s["block"] == "hf"}
    pool = [s for s in p["scenes"] if s["purpose"] != "cta" and not s.get("locked") and s["narration"]
            and not (longer and s["id"] in caps and word_count(s["narration"]) >= caps[s["id"]] - 1)]
    if not pool:
        return total
    per_scene = (secs - total) / len(pool)
    for k, s in enumerate(pool):
        target = max(5, round(word_count(s["narration"]) + per_scene * SPOKEN_WPS))
        if s["id"] in caps:
            target = min(target, caps[s["id"]])
        progress(f"fitting the length: scene {p['scenes'].index(s) + 1}", 0.5 + 0.4 * k / len(pool))
        how = prompts.line("voice_longer" if longer else "voice_shorter", target=target)
        try:
            SceneWriter.of(pid).edit(s["id"], how, words=(max(4, target - 3), target + 3))
        except Exception as e:
            check_cancel()
            log(f"length fit skipped a scene: {e}", "warn")
    return total_duration(node.project(pid))


def retime(pid: str, secs: int | None = None) -> float:
    """No voice-over: every scene gets an equal share of the target length (code, not the model, does timing)."""
    p = node.project(pid)
    secs = secs or p["brief"]["durationSec"]
    if p["scenes"]:
        share = round(secs / len(p["scenes"]), 2)
        for s in p["scenes"]:
            if abs(s.get("hold", 0) - share) > 0.01:
                node.patch_scene(pid, s["id"], {"hold": share})
    return total_duration(node.project(pid))
