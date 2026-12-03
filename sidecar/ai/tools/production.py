"""Production: whole films, review and export."""

# No `from __future__ import annotations`: tool signatures use per-run Literal types that LangChain
# must resolve when it builds each tool's JSON Schema.
import re
from typing import Annotated, Literal

from langchain_core.tools import tool

from ..agents.film.graph import make_film as film_graph
from ..context.helpers.text import clip
from ..core import node
from ..core.jobs import progress
from .helpers.base import ToolContext


def tools(c: ToolContext) -> list:
    pid, run, frame_check = c.pid, c.run, c.frame_check

    @tool
    def make_film(
        request: Annotated[str, "what the film is about and how it should feel, in the user's words"],
        seconds: Annotated[int, "length in seconds"] = 30,
        look: Literal["auto", "clean", "cinematic", "hype", "noir", "dreamy", "retro", "editorial"] = "auto",
        voiceover: Annotated[bool, "true to add a narrator (its voice is chosen to fit the film)"] = False,
        replace_all: Annotated[bool, "true only if the user asked for a new film; it deletes every current scene"] = False,
    ) -> str:
        """Create a complete music-cut film: many short shots with real camera moves, kinetic typography and collages, cut on the beat, using the video's own photos and clips, and optionally a narrator. Replaces every current scene."""
        if node.project(pid)["scenes"] and not replace_all:
            return "Not done: a new film deletes every scene. Call again with replace_all=true only if the user asked for a new film; to change part of the video use the scene tools."
        if re.search(r"voice ?-?over|narrat|voice", run.scope.user_text.lower()):
            voiceover = True
        r = film_graph(pid, request, seconds, look, voiceover)
        media = f"{r['clips']} of your clips, {r['photos']} of your photos" if r["clips"] or r["photos"] else "no photos or clips (the video has none, so the shots are kinetic type; import media to use it)"
        run.done.append(f"Made a {r['look']} film: {r['shots']} shots, {media}, {r['lines']} narrator lines, {r['music']} music, {round(r['runtime'])}s at {r['bpm']} bpm")
        # Read every scene's frames before saying it's ready: text cut off at the edge is invisible in a contact sheet.
        checked = frame_check([s["id"] for s in node.project(pid)["scenes"]])
        return f"Film ready: look {r['look']}, {r['shots']} shots cut on a {r['bpm']} bpm beat, {media}, {r['lines']} narrator lines, {round(r['runtime'])} seconds, titled {r['title']!r}.{checked}"

    @tool
    def review_video() -> str:
        """Check every scene for problems: text that runs off the frame or overlaps, unreadable or missing words, blank frames, placeholder boxes, flicker, contrast."""
        progress("Reviewing every scene", 0.3)
        p = node.review(pid, True)
        problems = [f"scene {k + 1}: {i['message']}" for k, s in enumerate(p["scenes"]) for i in s["issues"] if i["severity"] != "info"]
        run.done.append("Reviewed every scene")
        if not problems:
            return "Every scene passed the layout, contrast and readability checks."
        shown = problems[:8]
        more = f", showing {len(shown)}" if len(shown) < len(problems) else ""
        return f"Found exactly {len(problems)} problem(s){more}:\n- " + "\n- ".join(clip(x, 140) for x in shown)

    @tool
    def export_video() -> str:
        """Render the final MP4 video."""
        progress("Exporting the video", 0.3)
        r = node.render(pid)
        run.done.append("Exported the video (download it from the Your video panel)")
        return f"Exported a {round(r['seconds'])}-second MP4. The user can download it from the Your video panel."

    return [make_film, review_video, export_video]
