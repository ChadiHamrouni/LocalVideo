"""Manim animations (titles, counters, equations, charts, graphs) rendered by the worker in sidecar/animator.

The worker has its own environment (Manim's pins stay away from torch/transformers) and runs as a
separate process, one render at a time. The model only ever supplies data for a fixed template; it
never writes code (the agent also reads web pages, so model-written code would be an injection risk).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path  # noqa: F401 (also used by contact_sheet_b64 / retime)

from ..core.jobs import log

ANIMATOR = Path(__file__).resolve().parents[2] / "animator"
PY = ANIMATOR / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
KINDS = ("title", "counter", "equation", "chart", "graph")
_one = threading.Lock()  # Cairo rendering is CPU-heavy: one animation at a time
THREADS = 4

# Mirrors the worker's guard, so bad input fails fast with a message the model can act on.
TEX_BANNED = re.compile(r"\\(input|include|write|read|openin|openout|immediate|catcode|def|edef|gdef|csname|usepackage|special|directlua|loop|newcommand|renewcommand)\b")


class CodeProblem(Exception):
    """The worker refused or failed model-written code; the message is worded for the model to fix it."""


def available() -> bool:
    return PY.exists()


def contact_sheet_b64(path: str, seconds: float, width: int = 1280) -> str:
    """Four frames (20/45/70/92% in) tiled 2x2 in time order, as one JPEG for the vision model."""
    import base64

    from . import video

    tools = video._ensure_tools()
    times = [seconds * k for k in (0.2, 0.45, 0.7, 0.92)]
    sel = "+".join(f"eq(n\\,{int(t * 30)})" for t in times)
    r = subprocess.run(
        [str(Path(tools) / f"ffmpeg{video.EXE}"), "-v", "error", "-i", path, "-vf", f"fps=30,select='{sel}',scale={width // 2}:-2,tile=2x2:padding=6:color=white",
         "-frames:v", "1", "-vsync", "0", "-q:v", "3", "-f", "image2", "pipe:1"],
        capture_output=True, timeout=60, creationflags=0x08000000 if sys.platform == "win32" else 0,
    )
    return base64.b64encode(r.stdout).decode() if r.returncode == 0 and r.stdout else ""


def visual_problems(path: str, seconds: float, request: str) -> list[str]:
    """The vision model looks at four frames: requested things that never appear, and messy overlaps."""
    from pydantic import BaseModel, Field

    from ..core.llm import structured

    class Look(BaseModel):
        shows: str = Field(max_length=300, description="what the four frames show, briefly")
        missing: list[str] = Field(description="objects, labels or equations the request asks for that are not visible in ANY of the four frames (empty if all are there)")
        overlapping: bool = Field(description="are texts or objects drawn on top of each other so they are hard to read?")
        overlap_detail: str = Field(max_length=160, description="which things overlap (empty if none)")

    img = contact_sheet_b64(path, seconds)
    if not img:
        return []
    try:
        v = structured(
            "vision", task="animation-check",
            system="You check frames of an educational animation against its request. Be strict and concrete. JSON only.",
            prompt=f"The image holds 4 frames of one animation, in time order (top-left, top-right, bottom-left, bottom-right). It should show: {request}",
            images=[img], schema=Look,
        )
    except Exception as e:
        log(f"animation visual check skipped: {e}", "warn", topic="animate")
        return []
    out = []
    if v.get("missing"):
        out.append("these are not visible: " + "; ".join(str(x) for x in v["missing"][:4]) + " (draw them and add them to the scene)")
    if v.get("overlapping"):
        out.append("things overlap: " + (v.get("overlap_detail") or "texts or objects are on top of each other") + " (use the layout rows and next_to with buff)")
    return out


def retime(path: str, factor: float) -> None:
    """Play a clip `factor` times faster in place (a last resort when the code's timing overran)."""
    from . import video

    tools = video._ensure_tools()
    tmp = path + ".fast.mp4"
    r = subprocess.run([str(Path(tools) / f"ffmpeg{video.EXE}"), "-v", "error", "-y", "-i", path, "-vf", f"setpts=PTS/{factor:.4f}", "-an", "-c:v", "libx264", "-crf", "16", "-preset", "veryfast", tmp],
                       capture_output=True, timeout=180, creationflags=0x08000000 if sys.platform == "win32" else 0)
    if r.returncode == 0:
        os.replace(tmp, path)


def frame_problems(path: str) -> list[str]:
    """Cheap look at the result (no model): a blank picture, or something cut off at the frame edge."""
    import numpy as np

    from . import video

    W, H = 320, 180
    G = video.gray_frames(path, 2, size=(W, H))
    if not len(G):
        return ["the video has no frames"]
    F = G.reshape(len(G), H, W)
    bg = float(np.median(F[:, :3, :3]))
    if all(float(np.abs(f - bg).max()) < 12 for f in F[len(F) // 3 :]):
        return ["nothing is visible: add mobjects with self.add or self.play, and do not FadeOut everything"]
    # Cut off or too close: content in the outer 3% along one side (outside the skill's safe area). Text there
    # leaves a dense run; a thin line merely crossing the band leaves a few pixels, so it doesn't count.
    bx, by = max(3, W * 3 // 100), max(3, H * 3 // 100)
    bands = {"top": F[:, :by, :], "bottom": F[:, -by:, :], "left": F[:, :, :bx].transpose(0, 2, 1), "right": F[:, :, -bx:].transpose(0, 2, 1)}
    cut = [side for side, b in bands.items() if int((np.abs(b - bg) > 40).sum(axis=(1, 2)).max()) > 12 + 2 * b.shape[1]]
    if cut:
        return [f"something is cut off at the {' and '.join(cut)} edge of the frame: keep everything inside x in [-6.3, 6.3] and y in [-3.5, 3.5] (scale it down or move it in)"]
    return []


_FUNCS = r"sin|cos|tan|cot|sec|csc|arcsin|arccos|arctan|sinh|cosh|tanh|log|ln|exp|lim|max|min|det"
_GREEK = r"alpha|beta|gamma|delta|epsilon|theta|lambda|mu|sigma|omega|phi|psi|rho|tau|pi|Delta|Sigma|Omega|Gamma|Lambda|Phi|Pi"


def tex_fix(s: str) -> str:
    """Plain math notation small models write instead of LaTeX: sqrt(x) -> \\sqrt{x}, sin -> \\sin, pi -> \\pi,
    * -> \\cdot, <= -> \\leq. Already-correct LaTeX passes through unchanged."""
    out, i = "", 0
    while i < len(s):  # sqrt(...) with balanced parentheses
        m = re.match(r"(?<!\\)sqrt\s*\(", s[i:]) if (i == 0 or s[i - 1] != "\\") else None
        if m:
            j, depth = i + m.end(), 1
            while j < len(s) and depth:
                depth += {"(": 1, ")": -1}.get(s[j], 0)
                j += 1
            out += r"\sqrt{" + tex_fix(s[i + m.end() : j - 1]) + "}"
            i = j
            continue
        out += s[i]
        i += 1
    s = re.sub(rf"(?<![\\a-zA-Z])({_FUNCS})(?![a-zA-Z])", r"\\\1", out)
    s = re.sub(rf"(?<![\\a-zA-Z])({_GREEK})(?![a-zA-Z])", r"\\\1", s)
    s = s.replace(">=", r"\geq ").replace("<=", r"\leq ").replace("!=", r"\neq ")
    return re.sub(r"(?<!\\)\*", r"\\cdot ", s)


def validate(spec: dict) -> list[str]:
    """Problems with a spec, in words the model can fix (empty = fine)."""
    k = spec.get("kind")
    errs: list[str] = []
    if k == "code":  # model-written: the worker's own static check is the gate (codecheck.py)
        return [] if spec.get("code", "").strip() else ["no code"]
    if k not in KINDS:
        return [f"kind must be one of {', '.join(KINDS)}"]
    if k == "title" and not spec.get("text", "").strip():
        errs.append("a title needs text")
    if k == "counter" and spec.get("to") is None:
        errs.append("a counter needs the number it counts to")
    if k == "equation":
        eqs = [e for e in spec.get("equations") or [] if e.strip()]
        if not eqs:
            errs.append("give 1-4 LaTeX equations, e.g. ['a^2 + b^2 = c^2']")
        if any(TEX_BANNED.search(e) for e in eqs):
            errs.append("equations may only use math commands (no \\input, \\def, \\usepackage...)")
    if k == "chart":
        if not spec.get("values") or len(spec.get("values") or []) != len(spec.get("labels") or []):
            errs.append("a chart needs labels and values of the same length")
    if k == "graph" and not re.fullmatch(r"[\sx0-9.+\-*/^()a-z_]*", spec.get("expression", "")):
        errs.append("the graph expression may only use x, numbers, + - * / ^, and sin cos tan exp log sqrt abs")
    return errs


def render(spec: dict, out_path: str, timeout: float = 300) -> dict:
    """Render to out_path (MP4). Returns {"file", "seconds"}; raises RuntimeError with the worker's last words."""
    if not available():
        raise RuntimeError("the animation worker isn't installed (run `uv sync` in sidecar/animator)")
    errs = validate(spec)
    if errs:
        raise ValueError("; ".join(errs))
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump({**spec, "out": out_path}, f)
        spec_file = f.name
    env = {**os.environ, "OMP_NUM_THREADS": str(THREADS), "PYTHONIOENCODING": "utf-8"}
    try:
        with _one:
            r = subprocess.run(
                [str(PY), str(ANIMATOR / "render.py"), spec_file], cwd=str(ANIMATOR), env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout, creationflags=0x08000000 if sys.platform == "win32" else 0,
            )
    finally:
        os.unlink(spec_file)
    line = next((x for x in r.stdout.splitlines() if x.startswith("RESULT ")), None)
    err = next((x for x in r.stdout.splitlines() if x.startswith("ERROR ")), None)
    if err:  # a fixable problem in model-written code
        raise CodeProblem(err[len("ERROR "):])
    if r.returncode != 0 or not line:
        tail = [x for x in (r.stderr or "").splitlines() if x.strip() and "Warning" not in x][-3:]
        log(f"animation failed: {' | '.join(tail)[:400]}", "warn", topic="animate")
        raise RuntimeError("; ".join(tail)[-300:] or "the animation worker failed")
    return json.loads(line[len("RESULT "):])
