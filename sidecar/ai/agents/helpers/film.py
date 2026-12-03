"""Small text and framing helpers for film mode: words of a description, whether a line says the title, joining short
narrator lines, cleaning the model's descriptions, how a still shot frames its picture."""

from __future__ import annotations

import re


def word_list(s: str) -> list[str]:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).split()


def says_title(text: str, title: str) -> bool:
    """Does the text say the title (or a run of its words, like "Pro" for "Example Studio Pro")?"""
    a, b = word_list(text), word_list(title)
    if not a or not b:
        return False
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return any(long_[i : i + len(short)] == short for i in range(len(long_) - len(short) + 1))


def join_short_lines(lines: list[str], lo: int = 6, hi: int = 17) -> list[str]:
    """Narrator lines under `lo` words are joined to the line before or after them ("Silence." + "The engine wakes."),
    as long as the joined line stays within `hi` words. A short line that fits nowhere is kept as written."""
    out: list[str] = []
    for x in (x.strip() for x in lines):
        if not x:
            continue
        prev = out[-1] if out else ""
        n_prev, n_x = len(prev.split()), len(x.split())
        if prev and (n_prev < lo or n_x < lo) and n_prev + n_x <= hi:
            out[-1] = f"{prev}{'' if prev[-1] in '.!?…,;:' else '.'} {x}"
        else:
            out.append(x)
    return out


def clean_desc(s: str) -> str:
    # Small models sometimes trail a stray token after every description ("..., d6").
    return re.sub(r"(,\s*|\s+)[a-z]\d{1,2}\s*$", "", s.strip(), flags=re.I).strip()


def frame_for(category: str, n: int, has_text: bool) -> str:
    """How the n-th still shot shows its picture: screenshots and interfaces in a device frame (a cropping zoom
    makes their text unreadable); photos mostly full screen, with every fourth one framed or revealed for variety."""
    if category in ("screenshot", "ui"):
        return ("browser", "card", "laptop")[n % 3]
    if n % 4 == 3:
        return ("card" if has_text else "mask") if (n // 4) % 2 == 0 else "split"
    return "full"
