"""Production: whole films, review and export."""

# No `from __future__ import annotations`: tool signatures use per-run Literal types that LangChain
# must resolve when it builds each tool's JSON Schema.
import re
from typing import Annotated, Literal

from langchain_core.tools import tool

from ..agents import film
from ..context.facts import clip, prop_text
from ..core import node
from ..core.jobs import log, progress
from .base import ToolContext


def tools(c: ToolContext) -> list:
    pid, run, names, voices = c.pid, c.run, c.names, c.voices
    scene_at, check_image, summary, _safe = c.scene_at, c.check_image, c.summary, c.safe
    Template, Transition = c.Template, c.Transition  # noqa: N806 (per-run Literal types)

    @tool
    @_safe
    def make_film(
        request: Annotated[str, "what the film is about and how it should feel, in the user's words"],
        seconds: Annotated[int, "length in seconds"] = 30,
        look: Literal["auto", "clean", "cinematic", "hype", "noir", "dreamy", "retro", "editorial"] = "auto",
        subject: Annotated[str, "what the photos should show, e.g. 'Ferrari' (the product or brand), or empty"] = "",
        footage: Literal["mixed", "video", "photos"] = "mixed",
        voiceover: Annotated[bool, "true to add a trailer-style narrator"] = False,
    ) -> str:
        """Create a complete music-cut film: many short shots with real camera moves, kinetic typography and collages, cut on the beat, with video clips and photos found on the web, and optionally a narrator. Replaces the current scenes."""
        if not node.settings()["assistant"]["webSearch"]:
            return "Error: web search is turned off in Settings, so no photos can be found."
        said = run.user_text.lower()
        if footage != "photos" and re.search(r"\bvideos?\b|footage|clips?\b|youtube", said):
            footage = "video"
        if re.search(r"voice ?-?over|narrat|voice", said):
            voiceover = True
        r = film.make_film(pid, request, seconds, look, subject, footage, voiceover)
        run.done.append(f"Made a {r['look']} film: {r['shots']} shots, {r['clips']} video clips, {r['photos']} photos, {r['lines']} narrator lines, {r['music']} music, {round(r['runtime'])}s at {r['bpm']} bpm")
        return f"Film ready: look {r['look']}, {r['shots']} shots cut on a {r['bpm']} bpm beat, {r['clips']} video clips and {r['photos']} photos, {r['lines']} narrator lines, {round(r['runtime'])} seconds, titled {r['title']!r}."

    @tool
    @_safe
    def review_video() -> str:
        """Check every scene for layout, contrast and readability problems (a vision model looks at each frame)."""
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
    @_safe
    def export_video() -> str:
        """Render the final MP4 video."""
        progress("Exporting the video", 0.3)
        r = node.render(pid)
        run.done.append("Exported the video (download it from the Your video panel)")
        return f"Exported a {round(r['seconds'])}-second MP4. The user can download it from the Your video panel."

    return [make_film, review_video, export_video]
