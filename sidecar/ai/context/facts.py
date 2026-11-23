"""Text helpers shared by the director and the agent: the brief as prompt text, and the
"no invented numbers" check (every figure shown or spoken must appear in the facts)."""

from __future__ import annotations

import re
from typing import Any

WORDS_PER_SEC = 2.5
# Measured speaking rate of the TTS voices (words per second of audio), used to size lines for a target length.
SPOKEN_WPS = 2.75

NUMBER_WORDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "twenty": 20, "hundred": 100, "thousand": 1000, "million": 1_000_000,
}


def word_count(s: str) -> int:
    return len((s or "").split())


def brief_text(p: dict) -> str:
    b = p["brief"]
    lines = [
        f"Product: {b['product']}",
        f"What it is: {b['description']}",
        ("Key features:\n" + "\n".join(f"- {f}" for f in b["features"])) if b["features"] else "",
        f"Audience: {b['audience']}",
        f"Tone: {b['tone']}",
        f"Call to action: {b['cta']}" if b.get("cta") else "",
        f"URL: {b['url']}" if b.get("url") else "",
    ]
    return "\n".join(x for x in lines if x)


def asset_list(p: dict) -> str:
    if not p["assets"]:
        return ""
    return "Uploaded visuals:\n" + "\n".join(f"- {a['id']}: {a.get('category') or a['kind']} - {a.get('caption') or '(not described yet)'}" for a in p["assets"])


def numbers_in(text: str) -> set[float]:
    """Every number written as digits ("8 GB" -> 8, "1080p" -> 1080, "1,000" -> 1000)."""
    t = re.sub(r"(\d),(\d)", r"\1\2", text or "")
    return {float(x) for x in re.findall(r"\d+(?:\.\d+)?", t)}


def claimed_numbers(text: str) -> list[float]:
    """Numbers as digits or words ("five languages"). 0 and 1 are too generic to check."""
    out = numbers_in(text)
    for w in re.findall(r"[a-z]+", (text or "").lower()):
        if w in NUMBER_WORDS:
            out.add(float(NUMBER_WORDS[w]))
    return sorted(n for n in out if n > 1)


def prop_text(v: Any, key: str = "") -> str:
    """Visible text of a scene's props, without code, links, icons and asset ids."""
    if key in ("code", "url", "icon", "asset", "motion", "shots"):
        return ""
    if isinstance(v, str):
        return "" if v.startswith("asset_") else v
    if isinstance(v, list):
        return " ".join(prop_text(x) for x in v)
    if isinstance(v, dict):
        return " ".join(prop_text(x, k) for k, x in v.items())
    if isinstance(v, (int, float)) and not isinstance(v, bool) and key != "value":
        return str(v)
    return ""


def fmt_num(n: float) -> str:
    return str(int(n)) if float(n).is_integer() else str(n)


def clip(s: str, n: int) -> str:
    s = s or ""
    return s if len(s) <= n else s[: n - 1] + "…"
