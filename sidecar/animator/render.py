"""Manim worker: renders one animation from a JSON spec to an MP4, in its own process and environment.

    python render.py <spec.json>      -> prints "RESULT {...}" (file, seconds)

Kinds (the model fills in data, never code):
  title     big text writing on in the theme gradient, an underline sweep and a subtitle
  counter   a number counting up (prefix/suffix, decimals) with a progress ring and a label
  equation  LaTeX equations written on, each morphing into the next (TransformMatchingTex)
  chart     bars growing from a baseline with values counting up and category labels
  graph     axes, a function curve drawn on, a dot riding along it, an optional LaTeX label

Safety: equations go to LaTeX with file/shell primitives refused; graph expressions are parsed with a
whitelist (x, numbers, + - * / **, sin cos tan exp log sqrt abs, pi, e), never eval'd.
"""

from __future__ import annotations

import ast
import json
import math
import re
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
from manim import (
    DOWN, LEFT, ORIGIN, RIGHT, UP, Arc, Axes, Create, Dot, FadeIn, GrowFromEdge, Line, LaggedStart, MathTex, MoveAlongPath,
    Rectangle, Scene, TexTemplate, Text, TransformMatchingTex, ValueTracker, VGroup, Write, always_redraw, config, linear,
    rate_functions, smooth, tempconfig,
)

TEX_BANNED = re.compile(r"\\(input|include|write|read|openin|openout|immediate|catcode|def|edef|gdef|csname|usepackage|special|directlua|loop|newcommand|renewcommand)\b")
MIN_TEX = TexTemplate(documentclass=r"\documentclass[preview]{standalone}", preamble=r"\usepackage{amsmath}" "\n" r"\usepackage{amssymb}")
FUNCS = {"sin": np.sin, "cos": np.cos, "tan": np.tan, "exp": np.exp, "log": np.log, "sqrt": np.sqrt, "abs": np.abs, "tanh": np.tanh}
CONSTS = {"pi": math.pi, "e": math.e}


# ---------------------------------------------------------------- safe expression -> function of x
def parse_expr(src: str):
    tree = ast.parse(src.replace("^", "**"), mode="eval")

    def ev(n, x):
        if isinstance(n, ast.Expression):
            return ev(n.body, x)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.Name):
            if n.id == "x":
                return x
            if n.id in CONSTS:
                return CONSTS[n.id]
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = ev(n.operand, x)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            a, b = ev(n.left, x), ev(n.right, x)
            if isinstance(n.op, ast.Add):
                return a + b
            if isinstance(n.op, ast.Sub):
                return a - b
            if isinstance(n.op, ast.Mult):
                return a * b
            if isinstance(n.op, ast.Div):
                return a / b if b != 0 else float("nan")
            return a**b
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS and len(n.args) == 1 and not n.keywords:
            return FUNCS[n.func.id](ev(n.args[0], x))
        raise ValueError(f"not allowed in a graph expression: {ast.dump(n)[:60]}")

    ev(tree, 1.0)  # validate once
    return lambda x: float(ev(tree, x))


def fmt(x: float, d: int, big: bool) -> str:
    """Thousands separators only for big numbers: 1080p and 2024 read wrong as 1,080p and 2,024."""
    return f"{x:,.{d}f}" if big else f"{x:.{d}f}"


def check_tex(s: str) -> str:
    if TEX_BANNED.search(s):
        raise ValueError("equation uses a LaTeX command that isn't allowed")
    return s


# ---------------------------------------------------------------- look
def pick_font(want: str) -> str:
    try:
        import manimpango

        have = set(manimpango.list_fonts())
    except Exception:
        return want
    for f in (want, "Inter", "Segoe UI", "Helvetica Neue", "Arial"):
        if f in have:
            return f
    return want


def fit(m, max_w: float, max_h: float | None = None):
    if m.width > max_w:
        m.scale_to_fit_width(max_w)
    if max_h and m.height > max_h:
        m.scale_to_fit_height(max_h)
    return m


class Base(Scene):
    spec: dict = {}

    def setup(self):
        t = self.spec.get("theme") or {}
        self.bg = t.get("background", "#05090c")
        self.primary = t.get("primary", "#22d3ee")
        self.accent = t.get("accent", "#a5f3fc")
        self.ink = t.get("text", "#f5f7fa")
        self.font = pick_font(t.get("font", "Inter"))
        self.S = max(2.5, min(12.0, float(self.spec.get("seconds", 5))))
        self.FW = config.frame_width

    def text(self, s: str, size: float, weight: str = "BOLD", color: str | None = None):
        return Text(s, font=self.font, weight=weight, font_size=size, color=color or self.ink)

    def hold_rest(self, used: float):
        self.wait(max(0.3, self.S - used))


# ---------------------------------------------------------------- kinds
class Title(Base):
    def construct(self):
        sp = self.spec
        head = fit(self.text(sp.get("text", ""), 200), self.FW * 0.86, 3.4)
        head.set_color_by_gradient(self.ink, self.accent, self.primary)
        sub = fit(self.text(sp.get("subtitle", ""), 66, "NORMAL", self.ink), self.FW * 0.74) if sp.get("subtitle") else None
        line = Line(LEFT * min(head.width * 0.25, self.FW * 0.2), RIGHT * min(head.width * 0.25, self.FW * 0.2), color=self.primary, stroke_width=8)
        group = VGroup(head, line, *( [sub] if sub else [])).arrange(DOWN, buff=0.45).move_to(ORIGIN)
        w = min(1.8, self.S * 0.35)
        self.play(Write(head, run_time=w, rate_func=smooth))
        self.play(Create(line, run_time=0.5, rate_func=rate_functions.ease_out_cubic))
        used = w + 0.5
        if sub:
            self.play(FadeIn(sub, shift=UP * 0.25, run_time=0.6))
            used += 0.6
        self.hold_rest(used)


class Counter(Base):
    def construct(self):
        sp = self.spec
        a, b = float(sp.get("from", 0)), float(sp.get("to", 100))
        d = int(sp.get("decimals", 0))
        pre, suf = sp.get("prefix", ""), sp.get("suffix", "")
        v = ValueTracker(a)
        R, C = 2.75, UP * 0.45
        # The number always fits inside the ring, sized for its final (widest) value so it doesn't jump.
        big = max(abs(a), abs(b)) >= 10000
        widest = self.text(f"{pre}{fmt(max(abs(a), abs(b)), d, big)}{suf}", 220)
        k = min(1.0, (2 * R * 0.74) / widest.width, (R * 0.9) / widest.height)
        num = always_redraw(lambda: self.text(f"{pre}{fmt(v.get_value(), d, big)}{suf}", 220).scale(k).move_to(C))
        track = Arc(radius=R, start_angle=PI_2, angle=-TAU_, color=self.ink, stroke_width=8, stroke_opacity=0.12).move_arc_center_to(C)
        ring = always_redraw(lambda: Arc(radius=R, start_angle=PI_2, angle=-TAU_ * max(1e-3, (v.get_value() - a) / ((b - a) or 1)), stroke_width=14).set_color_by_gradient(self.primary, self.accent).move_arc_center_to(C))
        label = fit(self.text(sp.get("label", ""), 60, "NORMAL", self.ink), self.FW * 0.74).next_to(track, DOWN, buff=0.35) if sp.get("label") else None
        self.add(track, ring, num)
        if label:
            self.play(FadeIn(label, shift=UP * 0.2, run_time=0.4))
        run = max(1.2, self.S * 0.6)
        self.play(v.animate(rate_func=rate_functions.ease_out_cubic).set_value(b), run_time=run)
        self.hold_rest(run + (0.4 if label else 0))


class Equation(Base):
    def construct(self):
        sp = self.spec
        eqs = [check_tex(e) for e in (sp.get("equations") or [])[:4] if e.strip()] or ["E = mc^2"]
        # Bold-ish strokes: Computer Modern's hairlines vanish on video.
        mk = lambda e: fit(MathTex(e, tex_template=MIN_TEX, color=self.ink, font_size=170).set_stroke(self.ink, width=1.6), self.FW * 0.86, 3.8)  # noqa: E731
        cur = mk(eqs[0])
        cap = fit(self.text(sp.get("caption", ""), 58, "NORMAL", self.accent), self.FW * 0.74).to_edge(DOWN, buff=0.9) if sp.get("caption") else None
        step = max(0.9, self.S * 0.7 / len(eqs))
        self.play(Write(cur, run_time=min(2.0, step)))
        used = min(2.0, step)
        if cap:
            self.play(FadeIn(cap, shift=UP * 0.2, run_time=0.5))
            used += 0.5
        for e in eqs[1:]:
            self.wait(0.35)
            nxt = mk(e)
            self.play(TransformMatchingTex(cur, nxt, run_time=min(1.6, step)))
            cur = nxt
            used += 0.35 + min(1.6, step)
        under = Line(LEFT, RIGHT, color=self.primary, stroke_width=5).set_width(cur.width * 0.6).next_to(cur, DOWN, buff=0.35)
        self.play(Create(under, run_time=0.4))
        self.hold_rest(used + 0.4)


class Chart(Base):
    def construct(self):
        sp = self.spec
        labels = [str(x)[:18] for x in (sp.get("labels") or [])][:8]
        values = [float(x) for x in (sp.get("values") or [])][: len(labels)]
        if not values:
            labels, values = ["A", "B", "C"], [3, 5, 8]
        suf, d = sp.get("suffix", ""), int(sp.get("decimals", 0))
        n, top = len(values), max(max(values), 1e-9)
        H, W = 4.0, min(self.FW * 0.8, max(6.0, 2.8 * n))
        bw = W / n * 0.56
        base_y = -2.35
        title = fit(self.text(sp.get("title", ""), 84), self.FW * 0.84).to_edge(UP, buff=0.5) if sp.get("title") else None
        if title:  # the tallest bar and its value stay clear of the title
            H = min(H, title.get_bottom()[1] - 1.05 - base_y)
        baseline = Line(LEFT * W / 2, RIGHT * W / 2, color=self.ink, stroke_width=3, stroke_opacity=0.35).shift(UP * base_y)
        bars, tags, nums, trackers = VGroup(), VGroup(), [], []
        for i, (lab, val) in enumerate(zip(labels, values)):
            x = -W / 2 + W / n * (i + 0.5)
            h = max(0.05, H * val / top)
            bar = Rectangle(width=bw, height=h, stroke_width=0, fill_opacity=1).set_fill(color=[self.primary, self.accent]).move_to([x, base_y + h / 2, 0])
            bars.add(bar)
            tags.add(fit(self.text(lab, 48, "NORMAL"), W / n * 0.86).move_to([x, base_y - 0.5, 0]))
            t = ValueTracker(0)
            trackers.append((t, val))
            big = top >= 10000
            vk = min(1.0, (W / n * 0.9) / self.text(f"{fmt(val, d, big)}{suf}", 60).width)
            nums.append(always_redraw(lambda t=t, bar=bar, vk=vk, big=big: self.text(f"{fmt(t.get_value(), d, big)}{suf}", 60).scale(vk).next_to(bar, UP, buff=0.2)))
        if title:
            self.play(FadeIn(title, shift=DOWN * 0.2, run_time=0.5))
        self.play(Create(baseline, run_time=0.4), FadeIn(tags, run_time=0.4))
        self.add(*nums)
        grow = max(1.2, self.S * 0.45)
        self.play(
            LaggedStart(*[GrowFromEdge(b, DOWN) for b in bars], lag_ratio=0.18, run_time=grow),
            *[t.animate(run_time=grow, rate_func=rate_functions.ease_out_cubic).set_value(v) for t, v in trackers],
        )
        self.hold_rest(grow + 0.4 + (0.5 if title else 0))


class Graph(Base):
    def construct(self):
        sp = self.spec
        f = parse_expr(sp.get("expression", "sin(x)"))
        x0, x1 = float(sp.get("x_min", -3)), float(sp.get("x_max", 3))
        xs = np.linspace(x0, x1, 200)
        ys = [f(x) for x in xs]
        finite = [y for y in ys if math.isfinite(y)]
        y0, y1 = (min(finite), max(finite)) if finite else (-1, 1)
        pad = (y1 - y0) * 0.15 or 1
        raw = f
        f = lambda x: (lambda y: y if math.isfinite(y) else y0)(raw(x))  # noqa: E731  (log/sqrt of negatives: stay on the floor)
        title = fit(self.text(sp.get("title", ""), 80), self.FW * 0.84).to_edge(UP, buff=0.45) if sp.get("title") else None
        ax = Axes(x_range=[x0, x1, (x1 - x0) / 6], y_range=[y0 - pad, y1 + pad, (y1 - y0 + 2 * pad) / 4], x_length=self.FW * 0.82, y_length=5.3 if title else 6.4,
                  axis_config={"color": self.ink, "stroke_opacity": 0.45, "stroke_width": 3, "include_tip": False, "include_numbers": False})
        ax.move_to(DOWN * 0.55 if title else ORIGIN)
        curve = ax.plot(f, x_range=[x0, x1], use_smoothing=True).set_stroke(width=9).set_color_by_gradient(self.primary, self.accent)
        label = None
        if sp.get("label"):
            # Top-right corner, inside the plot area.
            label = fit(MathTex(check_tex(sp["label"]), tex_template=MIN_TEX, color=self.accent, font_size=96).set_stroke(self.accent, width=1.2), self.FW * 0.38, 1.1)
            label.move_to(ax.get_corner(UP + RIGHT) + DOWN * (label.height / 2 + 0.15) + LEFT * (label.width / 2 + 0.2))
        if title:
            self.play(FadeIn(title, shift=DOWN * 0.2, run_time=0.5))
        self.play(Create(ax, run_time=0.7))
        draw = max(1.2, self.S * 0.4)
        self.play(Create(curve, run_time=draw, rate_func=linear))
        dot = Dot(color=self.ink, radius=0.11).move_to(curve.get_start())
        used = 0.7 + draw + (0.5 if title else 0)
        if label:
            self.play(Write(label, run_time=0.7))
            used += 0.7
        ride = max(0.8, self.S - used - 0.4)
        self.play(MoveAlongPath(dot, curve, run_time=ride, rate_func=smooth))
        self.hold_rest(used + ride)


PI_2 = math.pi / 2
TAU_ = math.tau
KINDS = {"title": Title, "counter": Counter, "equation": Equation, "chart": Chart, "graph": Graph}


# ---------------------------------------------------------------- model-written scenes
class CodeError(Exception):
    """A problem in model-written code, worded for the model to fix it (`exc`: the original exception, if any)."""

    def __init__(self, msg: str, exc: BaseException | None = None):
        super().__init__(msg)
        self.exc = exc


# Names small models write that mean an existing Manim name (lowercase constants, ManimGL leftovers).
ALIASES = {
    "constant": "linear", "origin": "ORIGIN", "up": "UP", "down": "DOWN", "left": "LEFT", "right": "RIGHT", "pi": "PI",
    "ShowCreation": "Create", "TextMobject": "Text", "TexMobject": "MathTex", "TexText": "Tex", "FadeInFrom": "FadeIn",
    "FadeInFromDown": "FadeIn", "FadeOutAndShift": "FadeOut", "GrowArrowFromStart": "GrowArrow", "CurvedArrowBetween": "CurvedArrow",
    "ease_in": "rate_functions.ease_in_quad", "ease_out": "rate_functions.ease_out_cubic", "ease_in_out": "smooth",
}
# Keyword -> (on this class) rename the call instead of dropping the keyword.
RECLASS = {("Rectangle", "corner_radius"): "RoundedRectangle"}
# Mobject methods that, called inside self.play(...), were meant as `.animate.<method>`.
MOB_METHODS = {"set_color", "set_fill", "set_stroke", "set_opacity", "shift", "move_to", "next_to", "scale", "rotate", "to_edge", "to_corner",
               "set_value", "become", "align_to", "set_x", "set_y", "stretch", "flip", "fade"}


def _has_animate(node) -> bool:
    while isinstance(node, (ast.Attribute, ast.Call, ast.Subscript)):
        if isinstance(node, ast.Attribute) and node.attr == "animate":
            return True
        node = node.func if isinstance(node, ast.Call) else node.value
    return False


def autofix(code: str, err: CodeError) -> tuple[str, str] | None:
    """Mechanical repairs that need no model: drop an invented keyword argument, or map a misspelled/old name
    to the real one. Returns (new code, what changed) or None when it isn't mechanical."""
    import traceback

    import manim
    from manim import rate_functions

    e = err.exc
    if e is None:
        return None
    frames = [f for f in traceback.extract_tb(e.__traceback__) if f.filename == "<animation>"]
    line = frames[-1].lineno if frames else None
    tree = ast.parse(code)
    msg = str(e)
    m = re.search(r"unexpected keyword argument '(\w+)'", msg)
    if m and line:
        kw, changed = m.group(1), None
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and getattr(n, "lineno", 0) <= line <= getattr(n, "end_lineno", 0) and any(k.arg == kw for k in n.keywords):
                fname = n.func.id if isinstance(n.func, ast.Name) else n.func.attr if isinstance(n.func, ast.Attribute) else ""
                if (fname, kw) in RECLASS and isinstance(n.func, ast.Name):
                    n.func.id, changed = RECLASS[(fname, kw)], f"{fname}(... {kw}=) -> {RECLASS[(fname, kw)]}"
                else:
                    n.keywords = [k for k in n.keywords if k.arg != kw]
                    changed = f"removed {kw}= from {fname or 'a call'} (line {line})"
        return (ast.unparse(tree), changed) if changed else None
    # self.play(eq[1].set_color(RED)) -> self.play(eq[1].animate.set_color(RED)): a method call passed to play
    if re.search(r"Unexpected argument .* passed to Scene\.play", msg) and line:
        changed = False
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "play" and n.lineno <= line <= (n.end_lineno or n.lineno):
                for a in n.args:
                    if isinstance(a, ast.Call) and isinstance(a.func, ast.Attribute) and a.func.attr in MOB_METHODS and not _has_animate(a.func.value):
                        a.func.value = ast.Attribute(value=a.func.value, attr="animate", ctx=ast.Load())
                        changed = True
        if changed:
            return ast.unparse(tree), f"added .animate inside self.play (line {line})"
    # m.remove_updater() with no function -> m.clear_updaters()
    if "remove_updater() missing 1 required positional argument" in msg:
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "remove_updater" and not n.args:
                n.func.attr = "clear_updaters"
        return ast.unparse(tree), "remove_updater() -> clear_updaters()"
    m = re.search(r"name '(\w+)' is not defined", msg)
    if m:
        bad = m.group(1)
        good = ALIASES.get(bad) or (f"rate_functions.{bad}" if hasattr(rate_functions, bad) else None) or (bad.upper() if hasattr(manim, bad.upper()) else None)
        if not good:
            return None
        expr = ast.parse(good, mode="eval").body
        for n in ast.walk(tree):
            for field, value in ast.iter_fields(n):
                if isinstance(value, ast.Name) and value.id == bad:
                    setattr(n, field, expr)
                elif isinstance(value, list):
                    setattr(n, field, [expr if isinstance(v, ast.Name) and v.id == bad else v for v in value])
        return ast.unparse(tree), f"{bad} -> {good}"
    return None


def scene_from_code(spec: dict) -> type:
    """Check, then load model-written code into a namespace with only safe builtins and allowed imports.
    The class it defines is padded to the requested duration."""
    import builtins

    from codecheck import ALLOWED_IMPORTS, BANNED_NAMES, check

    errs = check(spec.get("code", ""))
    if errs:
        raise CodeError("; ".join(errs))
    real_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):  # noqa: A002
        if level or name.split(".")[0] not in ALLOWED_IMPORTS:
            raise ImportError(f"importing {name} is not allowed")
        return real_import(name, globals, locals, fromlist, level)

    safe = {k: v for k, v in vars(builtins).items() if k not in BANNED_NAMES}
    safe["__import__"] = guarded_import
    ns: dict = {"__builtins__": safe, "__name__": "animation"}
    exec("from manim import *\nimport numpy as np\nimport math", ns)  # noqa: S102 (our own header)
    t = spec.get("theme") or {}
    seconds = max(1.5, min(20.0, float(spec.get("seconds", 6))))
    ns.update(BG=t.get("background", "#05090c"), PRIMARY=t.get("primary", "#22d3ee"), ACCENT=t.get("accent", "#fbbf24"),
              INK=t.get("text", "#f5f7fa"), MUTED=t.get("muted", "#94a3b8"), FONT=pick_font(t.get("font", "Inter")), DURATION=seconds)
    try:
        exec(compile(spec["code"], "<animation>", "exec"), ns)  # noqa: S102 (checked above, restricted builtins)
    except Exception as e:
        raise CodeError(describe_error(e, spec["code"]), e) from e
    from manim import Scene as _Scene

    found = [v for v in ns.values() if isinstance(v, type) and issubclass(v, _Scene) and v.__module__ == "animation"]
    cls = ns.get("Anim") if isinstance(ns.get("Anim"), type) else (found[0] if found else None)
    if cls is None:
        raise CodeError("define `class Anim(Scene):` with a `def construct(self):` method")

    class Padded(cls):
        def construct(self):
            super().construct()
            rest = seconds - self.renderer.time
            if rest > 0.05:
                self.wait(rest)

    return Padded


# Mistakes that render fine but show the wrong thing, found by watching the scene build (code mode only).
_WATCH: dict = {"updated": [], "shown": set()}


def watch_scene() -> None:
    """Record mobjects that get updaters (meant to move) and everything ever added to the scene (patched once)."""
    if _WATCH.get("on"):
        return
    _WATCH["on"] = True
    from manim import Mobject, ValueTracker
    from manim import Scene as _Scene

    add_updater, scene_add = Mobject.add_updater, _Scene.add

    def rec_updater(self, *a, **k):
        if not isinstance(self, ValueTracker):
            _WATCH["updated"].append(self)
        return add_updater(self, *a, **k)

    def rec_add(self, *mobs):
        for m in mobs:
            _WATCH["shown"].update(id(f) for f in m.get_family())
        return scene_add(self, *mobs)

    Mobject.add_updater, _Scene.add = rec_updater, rec_add


def watch_hints() -> list[str]:
    never = [m for m in _WATCH["updated"] if id(m) not in _WATCH["shown"]]
    kinds = list(dict.fromkeys(type(m).__name__ for m in never))
    return [f"{', '.join(kinds)} with an updater never appeared: add every object you made with self.add(...) or FadeIn/Create before moving it"] if kinds else []


# Error text -> what it almost always means in Manim code (small models can't map numpy errors to causes).
CAUSES = [
    (re.compile(r"inhomogeneous|setting an array element with a sequence|could not broadcast|operands could not be broadcast"),
     "a point must be exactly 3 plain numbers like [x, y, 0] or LEFT*2 + UP: don't put a mobject, a ValueTracker or a 2-number list inside it (use box.get_center(), tracker.get_value())"),
    (re.compile(r"unexpected keyword argument '(\w+)'"), "that parameter does not exist in Manim CE: remove it"),
    (re.compile(r"has no attribute '(\w+)'"), "that method or attribute does not exist in Manim CE: use only names from the API list"),
    (re.compile(r"is not defined"), "that name does not exist: use only names from the API list, or define it first"),
    (re.compile(r"latex|LaTeX|tex_file"), "the LaTeX in a MathTex is invalid: keep it simple (letters, numbers, = + - \\frac{}{} ^ _ \\cdot \\sum \\Rightarrow)"),
    (re.compile(r"NoneType"), "something returned None: don't chain methods that return nothing, and check the variable was assigned"),
]


def describe_error(e: BaseException, code: str = "") -> str:
    """'line N `source`: Type: message. Likely cause: ...' for the deepest frame in the model's code."""
    import traceback

    frames = [f for f in traceback.extract_tb(e.__traceback__) if f.filename == "<animation>"]
    where = ""
    if frames:
        n = frames[-1].lineno
        src = code.splitlines()[n - 1].strip() if code and 0 < n <= len(code.splitlines()) else ""
        where = f"line {n} `{src[:160]}`: " if src else f"line {n}: "
    msg = f"{type(e).__name__}: {str(e)[:240]}"
    cause = next((c for rx, c in CAUSES if rx.search(msg)), "")
    return f"{where}{msg}" + (f". Likely cause: {cause}" if cause else "")


def render(spec: dict) -> dict:
    if spec["kind"] == "code":
        watch_scene()
        fixes: list[str] = []
        for _ in range(8):  # mechanical repairs don't cost a model try
            _WATCH["updated"].clear()
            _WATCH["shown"].clear()
            try:
                r = _render(scene_from_code(spec), spec)
                return {**r, "hints": watch_hints(), "code": spec["code"], "autofixes": fixes}
            except CodeError as e:
                fixed = autofix(spec["code"], e)
                if not fixed:
                    raise
                spec = {**spec, "code": fixed[0]}
                fixes.append(fixed[1])
        raise CodeError("too many problems to repair: rewrite the code more simply")
    return _render(type("Anim", (KINDS[spec["kind"]],), {"spec": spec}), spec)


def _render(cls: type, spec: dict) -> dict:
    w, h = int(spec.get("width", 1920)), int(spec.get("height", 1080))
    tmp = Path(tempfile.mkdtemp(prefix="lr-manim-"))
    try:
        with tempconfig({
            "pixel_width": w, "pixel_height": h, "frame_height": 8.0, "frame_width": 8.0 * w / h, "frame_rate": int(spec.get("fps", 60)),
            "background_color": (spec.get("theme") or {}).get("background", "#05090c"), "media_dir": str(tmp), "disable_caching": True,
            "verbosity": "WARNING", "progress_bar": "none", "output_file": "anim",
        }):
            scene = cls()
            try:
                scene.render()
            except Exception as e:
                if spec["kind"] == "code":
                    raise CodeError(describe_error(e, spec["code"]), e) from e
                raise
            made = Path(scene.renderer.file_writer.movie_file_path)
            out = Path(spec["out"])
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(made), out)
            return {"file": str(out), "seconds": round(scene.renderer.time, 2)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    try:
        print("RESULT " + json.dumps(render(spec)), flush=True)
    except CodeError as e:  # a fixable problem in model-written code: one line for the model
        print("ERROR " + str(e).replace("\n", " "), flush=True)
        sys.exit(2)
