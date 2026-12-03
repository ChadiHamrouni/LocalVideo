"""Scene editing: look at the video, rewrite, add, delete, move, re-template, length, storyboard, voice-over."""

# No `from __future__ import annotations`: tool signatures use per-run Literal types that LangChain
# must resolve when it builds each tool's JSON Schema.
from typing import Annotated, Optional

from langchain_core.tools import tool

from ..agents.director import Director
from ..agents.writer import SceneWriter
from ..context.video_state import video_state
from ..core import node
from ..core.jobs import progress
from .helpers.base import ToolContext
from ..models.project import Project, Scene


def tools(c: ToolContext) -> list:
    pid, run, names = c.pid, c.run, c.names
    scene_at, check_image, summary, frame_check = c.scene_at, c.check_image, c.summary, c.frame_check
    Template, Frame = c.Template, c.Frame  # noqa: N806 (per-run Literal types)
    film_blocks = c.film_blocks

    def stays_a_cut(p: Project, s: Scene, template: str) -> bool:
        """A music-cut film is made of cuts: a slide in the middle breaks its rhythm (seen: an agent turned a film's
        opening shot into a statement, then a quote card). Cuts change their picture or words instead."""
        return p.get("audioStyle") == "film" and s["block"] in film_blocks and template not in film_blocks

    @tool
    def show_video() -> str:
        """Show the video's current scenes, length, colors, format, music and voice (scene numbers change after deletes, moves and adds)."""
        return video_state(node.project(pid), node.settings())

    @tool
    def edit_scene(
        scene: Annotated[int, "scene number"],
        instruction: Annotated[str, "what to change, in plain words"],
        template: Annotated[Optional[Template], f"switch the scene to this template too, or omit to keep it: {c.template_names}"] = None,
    ) -> str:
        """Rewrite one scene's on-screen text and/or voice-over, and switch its template if asked."""
        # Seen: asked for "the call to action template", a 4B agent sent "Change to cta-outro template" to edit_scene
        # three times; one tool that can do both is the one it reaches for.
        progress(f"Rewriting scene {scene}", 0.4)
        p, s = scene_at(scene)
        if stop := run.scope.edit_allowed(s["id"], scene):
            return stop
        if template and template != s["block"] and not stays_a_cut(p, s, template):
            p = Director(pid).regenerate(s["id"], template, instruction=instruction, exact=run.scope.quoted())
        else:
            p = SceneWriter.of(pid).edit(s["id"], instruction, exact=run.scope.quoted())
        new = next(x for x in p["scenes"] if x["id"] == s["id"])
        run.done.append(f"Edited scene {scene}")
        return f"Scene {scene} updated, {summary(new)}.{frame_check(s['id'])}"

    @tool
    def add_scene(
        after: Annotated[int, "scene number the new scene goes after (0 = at the start)"],
        template: Annotated[Template, f"the template: {c.template_names}"],
        about: Annotated[str, "what the scene should say or show"],
        image: Annotated[str, "asset id of one of the video's images (see Media in show_video), or empty"] = "",
    ) -> str:
        """Add a new scene to the video."""
        if stop := run.scope.add_allowed(after):
            return stop
        image = check_image(image)
        progress(f"Writing a new {names[template].lower()} scene", 0.4)
        before = {s["id"] for s in node.project(pid)["scenes"]}
        p = Director(pid).add(after, template, about, asset=image)
        i, s = next((i, s) for i, s in enumerate(p["scenes"]) if s["id"] not in before)
        run.done.append(f"Added a {names[template].lower()} scene (scene {i + 1})")
        return f"Added scene {i + 1} ({names[template]}), {summary(s)}.{frame_check(s['id'])}"

    @tool
    def delete_scene(scene: Annotated[int, "scene number"]) -> str:
        """Remove one scene from the video."""
        _, s = scene_at(scene)
        if stop := run.scope.delete_allowed(s["id"]):
            return stop
        node.delete_scene(pid, s["id"])
        run.done.append(f"Deleted scene {scene}")
        return f"Deleted scene {scene}. Call show_video to see the new numbering."

    @tool
    def move_scene(scene: Annotated[int, "scene number to move"], to: Annotated[int, "new position (scene number)"]) -> str:
        """Move a scene to another position."""
        p, s = scene_at(scene)
        if stop := run.scope.in_scope(s["id"]):
            return stop
        if to == scene:
            return f"Scene {scene} is already at position {to}."
        order = [x["id"] for x in p["scenes"] if x["id"] != s["id"]]
        order.insert(max(0, min(len(order), to - 1)), s["id"])
        node.reorder(pid, order)
        run.done.append(f"Moved scene {scene} to position {to}")
        return f"Moved scene {scene} to position {to}."

    @tool
    def change_template(
        scene: Annotated[int, "scene number"],
        template: Annotated[Template, f"the new template: {c.template_names}"],
        image: Annotated[str, "asset id of one of the video's images, or of a clip for templates that play video (see Media in show_video), or empty"] = "",
    ) -> str:
        """Show one scene with a different visual template, or a different image or clip (its text is rewritten to fit)."""
        p, s = scene_at(scene)
        image = check_image(image, clips="video" in c.media.get(template, []))
        if stop := run.scope.edit_allowed(s["id"], scene):
            return stop
        if s["block"] == template and not image:
            return f"Scene {scene} already uses {names[template]}."
        if stays_a_cut(p, s, template):
            return (f"Scene {scene} is a shot in a music-cut film and stays a shot. To show something else use change_picture; "
                    "to change its words use edit_scene.")
        progress(f"Switching scene {scene} to {names[template]}", 0.4)
        Director(pid).regenerate(s["id"], template, asset=image)
        run.done.append(f"Switched scene {scene} to {names[template]}")
        return f"Scene {scene} now uses {names[template]}.{frame_check(s['id'])}"

    @tool
    def change_picture(
        scene: Annotated[int, "scene number"],
        image: Annotated[str, "asset id of one of the video's images or clips (see Media in show_video)"],
        frame: Annotated[Frame, "how the picture is shown (keep = as now)"] = "keep",
    ) -> str:
        """Show a different picture in one scene (a shot, photo or screenshot scene), keeping its words and timing. Use it when a
        scene repeats a picture other scenes show, or the picture does not fit."""
        p, s = scene_at(scene)
        image = check_image(image, clips=True)
        if not image:
            return "Name one of the video's images or clips by its asset id (see Media in show_video)."
        if stop := run.scope.edit_allowed(s["id"], scene):
            return stop
        if "asset" not in s["props"]:
            return f"Scene {scene} shows no picture; use change_template to give it one."
        props = {**s["props"], "asset": image}
        if frame != "keep" and s["block"] == "shot":
            props["frame"] = frame
        # Screenshots and interfaces stay in a device frame: a full-screen crop makes their text unreadable (the same
        # rule films follow). Seen: an agent set frame "full" on every picture swap, undoing the device frames.
        category = next((a.get("category", "") for a in p["assets"] if a["id"] == image), "")
        if s["block"] == "shot" and category in ("screenshot", "ui") and props.get("frame", "full") == "full":
            props["frame"] = s["props"].get("frame") if s["props"].get("frame") not in (None, "full", "mask") else "browser"
        node.patch_scene(pid, s["id"], {"props": props})
        run.done.append(f"Changed the picture of scene {scene}")
        return f"Scene {scene} now shows {image}{'' if frame == 'keep' else f' ({frame})'}.{frame_check(s['id'])}"

    @tool
    def set_length(seconds: Annotated[int, "target length in seconds (10-180)"]) -> str:
        """Change the video's length and keep its scenes: the voice-over lines get longer or shorter to fit."""
        if stop := run.scope.whole_video_allowed():
            return stop
        progress(f"Fitting the video to {seconds} seconds", 0.3)
        total = Director(pid).resize(seconds)
        run.done.append(f"Fitted the video to {seconds} seconds (it now runs {round(total)}s)")
        gap = seconds - total
        hint = ""
        if abs(gap) > seconds * 0.15:
            hint = f" It is still {abs(round(gap))}s {'short' if gap > 0 else 'long'}: {'add' if gap > 0 else 'delete'} scenes to get closer, if the user wants."
        return f"Kept every scene; the video now runs {round(total)} seconds (target {seconds}).{hint}"

    @tool
    def rewrite_storyboard(
        replace_all: Annotated[bool, "true only if the user asked for a whole new or redone video; it deletes every current scene"] = False,
    ) -> str:
        """Throw away every scene and write the whole video again from the facts. Only for a new or redone video, never to fix, edit or add to scenes."""
        if stop := run.scope.whole_video_allowed():
            return stop
        if node.project(pid)["scenes"] and not replace_all:
            return (
                "Not done: this would delete every scene. To change part of the video use edit_scene, add_scene, "
                "change_template, delete_scene or move_scene. Call again with replace_all=true only if the user asked to redo the whole video."
            )
        progress("Rewriting the storyboard", 0.3)
        p = Director(pid).storyboard()
        run.done.append(f"Rewrote the storyboard ({len(p['scenes'])} scenes)")
        return f"Storyboard rewritten with {len(p['scenes'])} scenes."

    @tool
    def set_voiceover(on: Annotated[bool, "true = narrated video, false = no voice-over (text and music only)"]) -> str:
        """Turn the voice-over on or off."""
        p = node.project(pid)
        if p["brief"].get("voiceover", True) == on:
            return f"The voice-over is already {'on' if on else 'off'}."
        progress("Rewriting with a voice-over" if on else "Removing the voice-over", 0.3)
        r = Director(pid).set_voiceover(on)
        run.done.append("Turned the voice-over on" if on else "Turned the voice-over off")
        return f"Voice-over is now {'on' if on else 'off'}; the video runs {round(r['runtime'])}s."

    return [show_video, edit_scene, add_scene, delete_scene, move_scene, change_template, change_picture, set_length, rewrite_storyboard, set_voiceover]
