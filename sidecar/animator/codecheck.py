"""Static check of model-written Manim code, before it runs. Standard library only.

The coder model never sees web pages, but this is the boundary that matters: whatever reaches it, only
animation code runs. Allowed: manim, numpy, math, random. Refused: other imports, file/system/eval
builtins, dunder or private attribute access (sandbox escapes go through __class__/__globals__...),
manim classes that read files, changing manim's config, and LaTeX file/shell primitives.
"""

from __future__ import annotations

import ast
import re

ALLOWED_IMPORTS = {"manim", "numpy", "math", "random"}
BANNED_NAMES = {
    "open", "eval", "exec", "compile", "__import__", "globals", "locals", "vars", "getattr", "setattr", "delattr",
    "input", "breakpoint", "exit", "quit", "help", "memoryview", "os", "sys", "subprocess", "importlib", "builtins",
    "shutil", "pathlib", "socket", "ctypes", "pickle", "marshal", "threading", "multiprocessing",
    # manim mobjects/methods that read files from disk
    "ImageMobject", "SVGMobject", "Code", "add_sound", "VideoMobject",
}
TEX_BANNED = re.compile(r"\\(input|include|write|read|openin|openout|immediate|catcode|def|edef|gdef|csname|usepackage|special|directlua|loop|newcommand|renewcommand)\b")
MAX_CHARS = 12000


def check(code: str) -> list[str]:
    """Problems that stop the code from running (empty = allowed)."""
    if len(code) > MAX_CHARS:
        return [f"the code is too long ({len(code)} characters, max {MAX_CHARS})"]
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return [f"SyntaxError line {e.lineno}: {e.msg}"]
    errs: list[str] = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            bad = [a.name for a in n.names if a.name.split(".")[0] not in ALLOWED_IMPORTS]
            if bad:
                errs.append(f"line {n.lineno}: importing {', '.join(bad)} is not allowed (only manim, numpy, math, random)")
        elif isinstance(n, ast.ImportFrom):
            if (n.module or "").split(".")[0] not in ALLOWED_IMPORTS or n.level:
                errs.append(f"line {n.lineno}: importing from {n.module} is not allowed (only manim, numpy, math, random)")
        elif isinstance(n, ast.Name) and n.id in BANNED_NAMES:
            errs.append(f"line {n.lineno}: {n.id} is not allowed")
        elif isinstance(n, ast.Attribute):
            if n.attr.startswith("_"):
                errs.append(f"line {n.lineno}: attributes starting with an underscore ({n.attr}) are not allowed")
            elif n.attr in BANNED_NAMES:
                errs.append(f"line {n.lineno}: .{n.attr} is not allowed")
        elif isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            for t in targets:
                root = t
                while isinstance(root, (ast.Attribute, ast.Subscript)):
                    root = root.value
                if isinstance(root, ast.Name) and root.id == "config" and root is not t:
                    errs.append(f"line {n.lineno}: changing config is not allowed")
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and TEX_BANNED.search(n.value):
            errs.append(f"line {n.lineno}: that LaTeX command is not allowed")
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            errs.append(f"line {n.lineno}: global/nonlocal is not allowed")
    if not any(isinstance(n, ast.ClassDef) and any(isinstance(b, ast.FunctionDef) and b.name == "construct" for b in n.body) for n in tree.body):
        errs.append("define `class Anim(Scene):` with a `def construct(self):` method")
    return list(dict.fromkeys(errs))[:6]
