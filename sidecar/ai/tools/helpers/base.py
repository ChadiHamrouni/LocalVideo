"""Shared plumbing for the agent's tools: typed choices for the run and scene lookups (the run's middleware in
agents/chat.py serializes tool calls and returns their errors to the model)."""

from typing import Literal

from ...context import vocab
from ...context.helpers.text import clip, prop_text
from ...core import node
from ...core.jobs import log
from ...models.project import Project, Scene
from ..run import Run


class ToolContext:
    """Everything a tool module needs: the run, typed choices for this project, and helpers."""

    def __init__(self, run: Run, catalog: list[dict], voices: list[str]):
        self.run, self.pid, self.voices = run, run.pid, voices
        self.names = {b["id"]: b["name"] for b in catalog}
        # Structure from Node: the kinds of media each template draws, and the cuts of a music-cut film.
        self.media = {b["id"]: b.get("media") or [] for b in catalog}
        self.film_blocks = {b["id"] for b in catalog if b.get("film")}
        self.Template = Literal[tuple(b["id"] for b in catalog)]  # type: ignore[valid-type]
        self.Transition = Literal[tuple(vocab.transitions())]  # type: ignore[valid-type]
        self.Frame = Literal[("keep", *vocab.frames())]  # type: ignore[valid-type]  (keep = as the scene shows it now)
        # Ids with their names, for template parameters: seen: asked for "the call to action template", a 4B agent tried
        # statement, quote and chart ten times and never `cta-outro`, a bare id it did not connect to the name.
        self.template_names = ", ".join(f"{b['id']} ({b['name']})" for b in catalog)

    def scene_at(self, n: int) -> tuple[Project, Scene]:
        p = node.project(self.pid)
        ids = self.run.snapshot or [s["id"] for s in p["scenes"]]
        if not 1 <= n <= len(ids):
            raise ValueError(f"there is no scene {n}; the video has {len(ids)} scenes")
        s = next((x for x in p["scenes"] if x["id"] == ids[n - 1]), None)
        if not s:
            raise ValueError(f"scene {n} was already removed")
        return p, s

    def check_image(self, image: str, clips: bool = False) -> str:
        """A media id the video has: an image, or (clips=True) an image or a video clip."""
        image = (image or "").strip()
        if not image or image == "none":
            return ""
        kinds = ("image", "video") if clips else ("image",)
        if not any(a["id"] == image and a["kind"] in kinds for a in node.project(self.pid)["assets"]):
            what = "image or clip" if clips else "image"
            raise ValueError(f"there is no {what} asset {image!r}; use the id of one of the video's {what}s (see Media in show_video)")
        return image

    def frame_check(self, sid: str | list[str]) -> str:
        """Render scenes and read their frames (OCR: text cut off or off the edge, overlapping, unreadable; layout
        probes; flicker): no language model. The result goes back to the model, so it can fix what it just made.
        Naming the scenes keeps it to these checks (a review of the whole video also runs the slower vision look)."""
        ids = [sid] if isinstance(sid, str) else list(sid)
        try:
            p = node.review(self.pid, vision=False, scenes=ids)
        except Exception as e:
            log(f"frame check of {len(ids)} scene(s) failed: {e}", "warn", topic="chat")
            return ""
        found = [
            (f"scene {k + 1}: " if len(ids) > 1 else "") + i["message"]
            for k, s in enumerate(p["scenes"])
            if s["id"] in ids
            for i in s.get("issues", [])
            if i["source"] == "frames" and i["severity"] != "info"
        ]
        return f" Frame check found: {'; '.join(found)}" if found else " Frame check: text fits and nothing broken on screen."

    @staticmethod
    def summary(s: Scene) -> str:
        return f'on screen: "{clip(prop_text(s["props"]), 160)}"; voice-over: "{s["narration"]}"'
