"""Animation: Manim-rendered titles, counters, equations, charts and graphs as new scenes."""

# No `from __future__ import annotations`: LangChain must resolve the Literal/Annotated types for the tool schema.
import os
import shutil
import tempfile
from typing import Annotated, Literal

from langchain_core.tools import tool

from ..agents import animator
from ..context.facts import clip
from ..core import node
from ..core.jobs import progress
from ..media import animate as anim
from .base import ToolContext

SIZE = {"16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1080, 1080)}


def tools(c: ToolContext) -> list:
    pid, run, _safe = c.pid, c.run, c.safe

    @tool
    @_safe
    def animate(
        kind: Literal["title", "counter", "equation", "chart", "graph"],
        after: Annotated[int, "scene number it goes after (0 = at the start)"],
        text: Annotated[str, "title: the headline; counter: the label under the number; chart/graph: the title on top"] = "",
        subtitle: Annotated[str, "title only: a smaller line under the headline"] = "",
        number: Annotated[float, "counter only: the number it counts up to"] = 0,
        start_from: Annotated[float, "counter only: the number it starts from"] = 0,
        decimals: Annotated[int, "counter/chart: digits after the decimal point"] = 0,
        prefix: Annotated[str, "counter only: text before the number, e.g. '$'"] = "",
        suffix: Annotated[str, "counter/chart: unit after the number, e.g. '%', 'x', ' GB'"] = "",
        equations: Annotated[list[str], "equation only: 1-4 LaTeX equations shown in turn, each morphing into the next, e.g. ['a^2 + b^2 = c^2']"] = [],  # noqa: B006
        caption: Annotated[str, "equation only: a short line under the equation"] = "",
        labels: Annotated[list[str], "chart only: one short label per bar"] = [],  # noqa: B006
        values: Annotated[list[float], "chart only: one value per bar, same order as labels"] = [],  # noqa: B006
        expression: Annotated[str, "graph only: y as a function of x, e.g. 'sin(x) * exp(-x/4)' or 'x^2'"] = "",
        x_min: Annotated[float, "graph only: left end of the x axis"] = -3,
        x_max: Annotated[float, "graph only: right end of the x axis"] = 3,
        curve_label: Annotated[str, "graph only: LaTeX label for the curve, e.g. 'y = x^2'"] = "",
        seconds: Annotated[float, "how long the animation plays (2.5-12)"] = 4.0,
    ) -> str:
        """Add an animated scene made with Manim, in the video's colors: an animated title, a number counting up,
        LaTeX equations that morph into each other, a bar chart that grows, or a function graph that draws itself."""
        if not anim.available():
            return "Error: the animation worker isn't installed (uv sync in sidecar/animator)."
        p = node.project(pid)
        t = p["theme"]
        w, h = SIZE.get(p["aspect"], (1920, 1080))
        spec = {
            "kind": kind, "seconds": max(2.5, min(12.0, seconds)), "width": w, "height": h, "fps": int(node.settings()["render"]["fps"]),
            "theme": {"background": t["background"], "primary": t["primary"], "accent": t["accent"], "text": t["text"], "font": t.get("font", "Inter")},
        }
        if kind == "title":
            spec.update(text=text, subtitle=subtitle)
        elif kind == "counter":
            spec.update({"from": start_from, "to": number, "decimals": decimals, "prefix": prefix, "suffix": suffix, "label": text})
        elif kind == "equation":
            spec.update(equations=[anim.tex_fix(e) for e in equations], caption=caption)
        elif kind == "chart":
            spec.update(title=text, labels=labels, values=values, suffix=suffix, decimals=decimals)
        else:
            spec.update(title=text, expression=expression, x_min=x_min, x_max=x_max, label=anim.tex_fix(curve_label))
        errs = anim.validate(spec)
        if errs:
            return "Error: " + "; ".join(errs)
        progress(f"Animating a {kind}", 0.4)
        out = os.path.join(tempfile.mkdtemp(prefix="lr-anim-"), f"{kind}.mp4")
        try:
            r = anim.render(spec, out)
            aid = node.import_file(pid, r["file"], audio=False, caption=f"Manim {kind}: {clip(text or caption or ' '.join(equations) or expression, 120)}")
        except Exception as e:
            return f"Error: the animation didn't render ({clip(str(e), 200)}). Fix the input and try again."
        finally:
            try:
                os.remove(out)
                os.rmdir(os.path.dirname(out))
            except OSError:
                pass
        at = max(0, min(len(p["scenes"]), after))
        what = text or caption or (equations[0] if equations else "") or expression or kind
        node.add_scene(pid, {
            "at": at, "purpose": "feature", "message": f"Animated {kind}: {clip(what, 100)}", "block": "animation",
            "props": {"asset": aid}, "narration": "", "voice": False, "hold": float(r["seconds"]),
        })
        run.done.append(f"Added an animated {kind} (scene {at + 1})")
        return f"Added scene {at + 1}: an animated {kind} ({r['seconds']:.1f}s)."

    @tool
    @_safe
    def custom_animation(
        after: Annotated[int, "scene number it goes after (0 = at the start)"],
        what: Annotated[str, "what the animation shows, in plain words: the objects, how they move, the labels"],
        seconds: Annotated[float, "how long it plays (3-15)"] = 6.0,
    ) -> str:
        """Add a custom Manim animation for what the animate tool's templates can't show: physics and motion
        (forces, collisions, orbits, falling objects), geometry, moving diagrams, step-by-step visual explanations.
        A separate coder model writes the Manim code."""
        if not anim.available():
            return "Error: the animation worker isn't installed (uv sync in sidecar/animator)."
        # Privilege separation: the coder gets the user's own words. The description written by this agent goes
        # along only if no web page was read in this turn (a page could have planted instructions in it).
        web_read = bool(run.sources or run.notes)
        request = run.user_text if web_read else f"{run.user_text}\nThis scene: {what}"
        p = node.project(pid)
        t = p["theme"]
        theme = {k: t[k] for k in ("background", "primary", "accent", "text", "muted") if k in t} | {"font": t.get("font", "Inter")}
        out = os.path.join(tempfile.mkdtemp(prefix="lr-anim-"), "custom.mp4")
        try:
            s = node.settings()
            r = animator.write_and_render(request, max(3.0, min(15.0, seconds)), theme, SIZE.get(p["aspect"], (1920, 1080)), int(s["render"]["fps"]), out,
                                          model_name=s["assistant"].get("animatorModel") or None)
            aid = node.import_file(pid, r["file"], audio=False, caption=f"Manim animation: {clip(what, 120)}")
        except Exception as e:
            return f"Error: the animation didn't work after {animator.MAX_TRIES} tries ({clip(str(e), 200)}). Try a simpler description."
        finally:
            shutil.rmtree(os.path.dirname(out), ignore_errors=True)  # our temp folder: the clip and every try
        at = max(0, min(len(p["scenes"]), after))
        node.add_scene(pid, {
            "at": at, "purpose": "feature", "message": f"Animation: {clip(what, 110)}", "block": "animation",
            "props": {"asset": aid}, "narration": "", "voice": False, "hold": float(r["seconds"]),
        })
        run.done.append(f"Added a custom animation (scene {at + 1})")
        note = f" Note: {r['warning']}" if r.get("warning") else ""
        return f"Added scene {at + 1}: a custom animation ({r['seconds']:.1f}s, written in {r['attempts']} tries).{note}"

    return [animate, custom_animation]
