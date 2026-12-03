"""Animation library: ~300 ready-made HyperFrames registry animations (text effects, titles, counters, charts,
UI mockups, CTAs, overlays) mounted as scenes with typed values. The model picks and fills; the item draws."""

# No `from __future__ import annotations`: LangChain must resolve the Annotated types for the tool schema.
from typing import Annotated, Any

from langchain_core.tools import tool

from ..context import visuals
from ..core import node
from .helpers.base import ToolContext
from .helpers.format import animation_line


def tools(c: ToolContext) -> list:
    pid, run = c.pid, c.run

    @tool
    def find_animation(what: Annotated[str, "what the animation should do, in a few words, e.g. 'number counting up', 'headline slam', 'bar chart', 'call to action', 'logo reveal', 'typing text'"]) -> str:
        """Search the animation library (ready-made animated titles, text effects, counters, charts, UI mockups, calls
        to action, logo stings, overlays). Returns matching animations with the values each one takes."""
        found = visuals.find_animations(pid, what, 6)
        if not found:
            return "Nothing matched. Try other words (e.g. 'title', 'text', 'chart', 'counter', 'cta', 'logo')."
        return "Animations (use add_animation with one of these names):\n" + "\n".join(animation_line(x) for x in found)

    @tool
    def add_animation(
        name: Annotated[str, "animation name from find_animation"],
        values: Annotated[dict[str, Any], "values by variable id, e.g. {'text': 'Ship it today'}; leave out ids to keep their defaults"],
        after: Annotated[int, "scene number it goes after (0 = at the start)"],
        seconds: Annotated[float, "how long it plays (1.5-10)"] = 3.0,
    ) -> str:
        """Add a library animation as a new scene, filled with your values."""
        if stop := c.run.scope.add_allowed(after):
            return stop
        p = node.project(pid)
        at = max(0, min(len(p["scenes"]), after))
        chk = node.post("/api/internal/blocks/hf/check", {"projectId": pid, "props": {"item": name, "values": values or {}}})
        if chk.get("errors"):
            return "Error: " + "; ".join(chk["errors"]) + ". Fix the values and call add_animation again."
        before = {s["id"] for s in p["scenes"]}
        after_p = node.add_scene(pid, {
            "at": at, "purpose": "feature", "message": f"Animation: {name}", "block": "hf",
            "props": {"item": name, "values": values or {}}, "narration": "", "voice": False, "hold": max(1.5, min(10.0, seconds)),
        })
        sid = next((s["id"] for s in after_p.get("scenes", []) if s["id"] not in before), "")
        run.done.append(f"Added the {name} animation (scene {at + 1})")
        return f"Added scene {at + 1}: {name}." + (c.frame_check(sid) if sid else "")

    return [find_animation, add_animation]
