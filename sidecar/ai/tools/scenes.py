"""Scene editing: look at the video, rewrite, add, delete, move, re-template, length, storyboard, voice-over."""

# No `from __future__ import annotations`: tool signatures use per-run Literal types that LangChain
# must resolve when it builds each tool's JSON Schema.
from typing import Annotated

from langchain_core.tools import tool

from ..agents import director
from ..context.video_state import video_state
from ..core import node
from ..core.jobs import log, progress
from .base import ToolContext


def tools(c: ToolContext) -> list:
    pid, run, names, voices = c.pid, c.run, c.names, c.voices
    scene_at, check_image, summary, _safe = c.scene_at, c.check_image, c.summary, c.safe
    Template, Transition = c.Template, c.Transition  # noqa: N806 (per-run Literal types)

    @tool
    @_safe
    def show_video() -> str:
        """Show the video's current scenes, length, colors, format, music and voice (scene numbers change after deletes, moves and adds)."""
        return video_state(node.project(pid), node.settings())

    @tool
    @_safe
    def edit_scene(scene: Annotated[int, "scene number"], instruction: Annotated[str, "what to change, in plain words"]) -> str:
        """Rewrite one scene's on-screen text and/or voice-over."""
        progress(f"Rewriting scene {scene}", 0.4)
        _, s = scene_at(scene)
        p = director.edit_scene(pid, s["id"], instruction, notes=run.notes_text())
        new = next(x for x in p["scenes"] if x["id"] == s["id"])
        run.done.append(f"Edited scene {scene}")
        return f"Scene {scene} updated, {summary(new)}"

    @tool
    @_safe
    def add_scene(
        after: Annotated[int, "scene number the new scene goes after (0 = at the start)"],
        template: Annotated[Template, "flow-diagram for a diagram or process, feature-grid for several features, statement for one strong line"],
        about: Annotated[str, "what the scene should say or show"],
        image: Annotated[str, "asset id of the image to show (from use_image), or empty"] = "",
    ) -> str:
        """Add a new scene to the video."""
        image = check_image(image)
        progress(f"Writing a new {names[template].lower()} scene", 0.4)
        before = {s["id"] for s in node.project(pid)["scenes"]}
        p = director.add_scene(pid, after, template, about, notes=run.notes_text(), asset=image)
        i, s = next((i, s) for i, s in enumerate(p["scenes"]) if s["id"] not in before)
        run.done.append(f"Added a {names[template].lower()} scene (scene {i + 1})")
        return f"Added scene {i + 1} ({names[template]}), {summary(s)}"

    @tool
    @_safe
    def delete_scene(scene: Annotated[int, "scene number"]) -> str:
        """Remove one scene from the video."""
        _, s = scene_at(scene)
        node.delete_scene(pid, s["id"])
        run.done.append(f"Deleted scene {scene}")
        return f"Deleted scene {scene}. Call show_video to see the new numbering."

    @tool
    @_safe
    def move_scene(scene: Annotated[int, "scene number to move"], to: Annotated[int, "new position (scene number)"]) -> str:
        """Move a scene to another position."""
        p, s = scene_at(scene)
        if to == scene:
            return f"Scene {scene} is already at position {to}."
        order = [x["id"] for x in p["scenes"] if x["id"] != s["id"]]
        order.insert(max(0, min(len(order), to - 1)), s["id"])
        node.reorder(pid, order)
        run.done.append(f"Moved scene {scene} to position {to}")
        return f"Moved scene {scene} to position {to}."

    @tool
    @_safe
    def change_template(
        scene: Annotated[int, "scene number"],
        template: Annotated[Template, "the new template"],
        image: Annotated[str, "asset id of the image to show (from use_image), or empty"] = "",
    ) -> str:
        """Show one scene with a different visual template, or a different image (its text is rewritten to fit)."""
        _, s = scene_at(scene)
        image = check_image(image)
        if s["block"] == template and not image:
            return f"Scene {scene} already uses {names[template]}."
        progress(f"Switching scene {scene} to {names[template]}", 0.4)
        director.regenerate_scene(pid, s["id"], template, notes=run.notes_text(), asset=image)
        run.done.append(f"Switched scene {scene} to {names[template]}")
        return f"Scene {scene} now uses {names[template]}."

    @tool
    @_safe
    def set_length(seconds: Annotated[int, "target length in seconds (10-180)"]) -> str:
        """Change the video's length. Rewrites the whole storyboard for the new length."""
        progress(f"Rewriting the video for {seconds} seconds", 0.3)
        total = director.set_length(pid, seconds)
        run.done.append(f"Rewrote the video for {seconds} seconds (it now runs {round(total)}s)")
        return f"Storyboard rewritten. Measured length is now {round(total)} seconds (target {seconds})."

    @tool
    @_safe
    def rewrite_storyboard() -> str:
        """Write the whole storyboard again from the facts, at the current target length."""
        progress("Rewriting the storyboard", 0.3)
        p = director.storyboard(pid)
        run.done.append(f"Rewrote the storyboard ({len(p['scenes'])} scenes)")
        return f"Storyboard rewritten with {len(p['scenes'])} scenes."

    @tool
    @_safe
    def set_voiceover(on: Annotated[bool, "true = narrated video, false = no voice-over (text and music only)"]) -> str:
        """Turn the voice-over on or off."""
        p = node.project(pid)
        if p["brief"].get("voiceover", True) == on:
            return f"The voice-over is already {'on' if on else 'off'}."
        progress("Rewriting with a voice-over" if on else "Removing the voice-over", 0.3)
        r = director.set_voiceover(pid, on)
        run.done.append("Turned the voice-over on" if on else "Turned the voice-over off")
        return f"Voice-over is now {'on' if on else 'off'}; the video runs {round(r['runtime'])}s."

    return [show_video, edit_scene, add_scene, delete_scene, move_scene, change_template, set_length, rewrite_storyboard, set_voiceover]
