"""The animation coder: a tool-less model that writes one Manim scene, with a render-and-repair loop.

Privilege separation from the chat agent:
- This model has no tools: it never browses, searches or reads pages.
- It only receives the user's own words (plus the chat agent's description when that agent read no web
  pages in this turn), the theme colors, the frame size and the duration.
- Its code runs only in the animator worker, after a static check, with restricted builtins and imports
  (sidecar/animator/codecheck.py). That check is the hard boundary; clean inputs are the first line.

Small-model rules (ManiBench findings): a compressed Manim CE skill with two complete working examples
(few-shot was the one prompt strategy that raised executability), an explicit list of old ManimGL names
(removed version mix-ups), no chain of thought (it brought version mix-ups back), and errors sent back
with the line number for up to MAX_TRIES attempts.
"""

from __future__ import annotations

import re
import time

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from .. import prompts
from ..core.jobs import check_cancel, log, progress
from ..core.llm import chat_model, strip_think
from ..media import animate as anim

MAX_TRIES = 3


def extract_code(text: str) -> str:
    m = re.search(r"```(?:python|py)?\s*\n(.*?)```", text, re.S)
    return (m.group(1) if m else text).strip()


def write_and_render(request: str, seconds: float, theme: dict, size: tuple[int, int], fps: int, out: str, role: str = "planner",
                     debug_dir: str | None = None, model_name: str | None = None) -> dict:
    """Write, render and check one animation. Returns {file, seconds, code, attempts, warning, autofixes}.
    With debug_dir, every try's code and its problems are saved there (try1.py, try2.py...).
    model_name overrides the role's Ollama model (the coder can use a bigger model than the rest)."""
    import copy

    from ..core import node

    w, h = size
    fw = 8.0 * w / h
    s = node.settings()
    if model_name:
        s = copy.deepcopy(s)
        s["roles"][role]["model"] = model_name
    model = chat_model(role, s)
    autofixes: list[str] = []
    msgs = [
        SystemMessage(prompts.text("manim_skill")),
        HumanMessage(
            f"Animation to make: {request.strip()}\n"
            f"DURATION = {seconds:.1f} seconds.\n"
            + ("" if abs(fw - 14.2) < 0.3 else f"This video is {w}x{h}: the frame is {fw:.1f} wide and 8 tall, so keep x in [{-fw / 2 + 0.8:.1f}, {fw / 2 - 0.8:.1f}].\n")
            + "Answer with the code only."
        ),
    ]
    last_err, best = "", None
    for attempt in range(1, MAX_TRIES + 1):
        check_cancel()
        progress(f"Writing the animation (try {attempt} of {MAX_TRIES})", 0.25 + 0.2 * attempt)
        t0 = time.time()
        code = extract_code(strip_think(str(model.invoke(msgs).content)))
        log(f"animation code, try {attempt}: {len(code)} chars in {time.time() - t0:.0f}s", topic="animate")
        out_k = out if attempt == 1 else f"{out[:-4]}.{attempt}.mp4"  # keep each try's clip: the best one wins
        try:
            r = anim.render({"kind": "code", "code": code, "seconds": seconds, "width": w, "height": h, "fps": fps, "theme": theme}, out_k)
            if r.get("autofixes"):  # the worker repaired invented keywords/names: keep working from its version
                autofixes += r["autofixes"]
                log(f"animation try {attempt}: repaired without the model: {'; '.join(r['autofixes'])}", topic="animate")
                code = r.get("code") or code
            problems = check(r, seconds, request)
            if not problems:
                return finish(r, code, attempt, [], seconds, out) | {"autofixes": autofixes}
            if best is None or len(problems) < len(best[3]):
                best = (r, code, attempt, problems)
            last_err = "; ".join(problems)
        except anim.CodeProblem as e:
            last_err = str(e)
        log(f"animation try {attempt}: {last_err[:300]}", "warn", topic="animate")
        if debug_dir:
            with open(f"{debug_dir}/try{attempt}.py", "w", encoding="utf-8") as f:
                f.write(code + "\n\n# PROBLEMS: " + last_err.replace("\n", " ") + "\n")
        msgs += [AIMessage(f"```python\n{code}\n```"), HumanMessage(f"Problems with that animation: {last_err}\nFix them and answer with the full corrected code only.")]
    if best:  # it renders, it just isn't perfect: the least-wrong try, with what's off in the warning
        return finish(*best, seconds, out) | {"autofixes": autofixes}
    raise anim.CodeProblem(last_err)


# The 4B vision model's "what's missing" answers were unreliable in testing (it listed things it could see as
# missing), so the frame check by a model is off by default; the structural checks below are exact.
VISUAL_CHECK = False


def check(r: dict, seconds: float, request: str) -> list[str]:
    """Cheapest first: what the worker saw while building, the timing, blank/cut-off frames, then (optionally) a vision model."""
    problems = list(r.get("hints") or [])
    if r["seconds"] > seconds * 1.15 + 0.3:
        problems.append(f"it lasts {r['seconds']:.1f} s but DURATION is {seconds:.1f} s: make all run_time and wait values add up to {seconds:.1f}")
    problems += anim.frame_problems(r["file"])
    if not problems and VISUAL_CHECK:
        problems += anim.visual_problems(r["file"], r["seconds"], request)
    return problems


def finish(r: dict, code: str, attempt: int, problems: list[str], seconds: float, out: str) -> dict:
    """Move the chosen try's clip to `out`; if its timing overran, speed it up to fit (at most 1.6x)."""
    import os

    if r["file"] != out:
        os.replace(r["file"], out)
    secs = r["seconds"]
    if secs > seconds * 1.05 and secs / seconds <= 2.5:
        anim.retime(out, secs / seconds)
        secs = seconds
    return {"file": out, "seconds": secs, "code": code, "attempts": attempt, "warning": "; ".join(problems)}
