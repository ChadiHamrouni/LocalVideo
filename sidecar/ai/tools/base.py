"""Shared plumbing for the agent's tools: the per-run state, the safety wrapper and scene lookups."""

import functools
import threading
from typing import Any, Callable, Literal

from ..context.facts import clip, prop_text
from ..core import node
from ..core.jobs import Cancelled, check_cancel, log

TRANSITIONS = ("blur", "fade", "fade-black", "zoom", "cut", "flash", "whip-left", "whip-right", "whip-up", "blur-cut", "pixel", "glitch", "circle", "radial", "wipe", "squeeze", "cover", "diagonal", "dissolve")


class Run:
    """What happened during one agent run: shown as the action list under the reply, plus web sources."""

    def __init__(self, pid: str):
        self.pid = pid
        self.done: list[str] = []
        self.sources: list[dict] = []  # pages the agent actually read
        self.notes: list[str] = []  # text of those pages, so scene writing may use (and is checked against) it
        self.titles: dict[str, str] = {}  # url -> title, from search results
        self.images: list[dict] = []  # candidates from the last find_images call
        self.user_text = ""  # the message being answered
        # Scene numbers in one model turn refer to the list as the model saw it, even when several calls in
        # that turn delete or move scenes: numbers resolve against this snapshot of scene ids.
        self.snapshot: list[str] = []
        self.lock = threading.Lock()  # tool calls run one at a time

    def take_snapshot(self) -> None:
        self.snapshot = [s["id"] for s in node.project(self.pid)["scenes"]]

    def notes_text(self) -> str:
        return clip(" ".join(self.notes), 2400)


class ToolContext:
    """Everything a tool module needs: the run, typed choices for this project, and helpers."""

    def __init__(self, run: Run, catalog: list[dict], voices: list[str]):
        self.run, self.pid, self.voices = run, run.pid, voices
        self.names = {b["id"]: b["name"] for b in catalog}
        self.Template = Literal[tuple(b["id"] for b in catalog)]  # type: ignore[valid-type]
        self.Transition = Literal[TRANSITIONS]  # type: ignore[valid-type]

    def safe(self, fn: Callable[..., str]) -> Callable[..., str]:
        """Serialize tool calls; errors go back to the model as text it can react to; cancel still stops the run."""
        run = self.run

        @functools.wraps(fn)
        def wrapper(*a: Any, **k: Any) -> str:
            with run.lock:
                check_cancel()
                try:
                    return fn(*a, **k)
                except Cancelled:
                    raise
                except Exception as e:
                    log(f"tool {fn.__name__} failed: {e}", "warn", topic="chat")
                    return f"Error: {e}"

        return wrapper

    def scene_at(self, n: int) -> tuple[dict, dict]:
        p = node.project(self.pid)
        ids = self.run.snapshot or [s["id"] for s in p["scenes"]]
        if not 1 <= n <= len(ids):
            raise ValueError(f"there is no scene {n}; the video has {len(ids)} scenes")
        s = next((x for x in p["scenes"] if x["id"] == ids[n - 1]), None)
        if not s:
            raise ValueError(f"scene {n} was already removed")
        return p, s

    def check_image(self, image: str) -> str:
        image = (image or "").strip()
        if not image or image == "none":
            return ""
        if not any(a["id"] == image and a["kind"] == "image" for a in node.project(self.pid)["assets"]):
            raise ValueError(f"there is no image asset {image!r}; call use_image first and use the id it returns")
        return image

    @staticmethod
    def summary(s: dict) -> str:
        return f'on screen: "{clip(prop_text(s["props"]), 160)}"; voice-over: "{s["narration"]}"'
