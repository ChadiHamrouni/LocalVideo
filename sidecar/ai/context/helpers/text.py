"""Text and number utilities: word counts, numbers in text (digits or words), visible prop text, clipping."""

from __future__ import annotations

import re
from typing import Any

NUMBER_WORDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "twenty": 20, "hundred": 100, "thousand": 1000, "million": 1_000_000,
}


def word_count(s: str) -> int:
    return len((s or "").split())


def flat(s: str) -> str:
    """Lowercase words and digits joined by single spaces, punctuation and quote marks dropped (an apostrophe inside a
    word stays: "it's"), to compare text written two ways."""
    return " ".join(re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)*", (s or "").lower()))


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


def strings_in(v: Any, key: str = "") -> str:
    """Every string in a scene's props, links and ids included (what fact checks read), except code (attribute access
    like `day.high` reads as a domain)."""
    if key == "code":
        return ""
    if isinstance(v, dict):
        return " ".join(strings_in(x, k) for k, x in v.items())
    if isinstance(v, list):
        return " ".join(strings_in(x) for x in v)
    return v if isinstance(v, str) else ""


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


# A link or a bare domain ("https://x.io/a", "www.x.com", "trailmate.app"): letters/digits/hyphens, a dot, a 2-10 letter ending.
URL_RE = re.compile(r"(?:https?://)?(?:www\.)?[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.[a-z]{2,10}(?:/[^\s\"'<>]*)?", re.I)
# Words with a dot that aren't web addresses (file names in code, abbreviations).
NOT_DOMAIN = re.compile(r"\.(py|js|ts|tsx|json|md|txt|html|css|csv|png|jpe?g|gif|mp4|mov|wav|mp3|pdf|exe|sh|yml|yaml|toml|lock|etc|e|g|i)$", re.I)


def urls_in(text: str) -> set[str]:
    """Web addresses in text, lowercased without scheme, "www." or a trailing slash."""
    out = set()
    for m in URL_RE.findall(text or ""):
        u = re.sub(r"^(https?://)?(www\.)?", "", m.lower()).rstrip("/.,")
        host = u.split("/")[0]
        if not NOT_DOMAIN.search(host) and not re.fullmatch(r"[\d.]+", host):
            out.add(u)
    return out


def foreign_chars(text: str, ref: str) -> str:
    """Characters from scripts the reference text never uses (Qwen models slip CJK characters into English output)."""
    seen = set(ref or "")
    return "".join(sorted({c for c in text or "" if ord(c) >= 0x2E80 and c not in seen}))


def fmt_num(n: float) -> str:
    return str(int(n)) if float(n).is_integer() else str(n)


def clip(s: str, n: int) -> str:
    s = s or ""
    return s if len(s) <= n else s[: n - 1] + "…"


# Words a finished phrase does not end on: a line ending with one was cut mid-sentence ("are audible in a").
_DANGLING = {"a", "an", "the", "of", "in", "to", "and", "or", "for", "with", "on", "at", "by", "from", "into", "is", "are", "your", "our", "its", "their", "as", "that"}
# Fields that lead into other words on screen (a prefix before rotating words, an eyebrow above a title) may end open.
_LEADS = re.compile(r"prefix|lead|before|kicker|eyebrow|intro", re.I)


def visible_fields(v: Any, key: str = "") -> list[tuple[str, str]]:
    """(field, text) for every piece of on-screen text in a scene's props."""
    if key in ("code", "url", "icon", "asset", "asset2", "motion", "shots", "item", "layout", "camera", "style", "kind"):
        return []
    if isinstance(v, str):
        return [] if v.startswith("asset_") or not v.strip() else [(key, v)]
    if isinstance(v, list):
        return [x for e in v for x in visible_fields(e, key)]
    if isinstance(v, dict):
        return [x for k, e in v.items() for x in visible_fields(e, k)]
    return []


def text_problems(props: Any, request: str) -> list[str]:
    """Visible text that would read as broken: markup the viewer would see literally ([768 seconds], **bold**), a line
    that stops mid-sentence, and rotating words that repeat the words around them ("Six" + "six")."""
    errs: list[str] = []
    allow_brackets = bool(re.search(r"[\[\]*<>]", request))
    fields = visible_fields(props)
    for k, t in fields:
        if not allow_brackets and re.search(r"\[[^\]]*\]|\*\*|<[^>]+>", t):
            errs.append(f'{k or "text"} shows markup literally ("{t[:50]}"): write plain words; the template does its own emphasis')
        ws = re.findall(r"[A-Za-z']+", t)
        if len(ws) >= 3 and ws[-1].lower() in _DANGLING and not _LEADS.search(k) and not re.search(r"[.!?:]\s*$", t):
            errs.append(f'{k or "text"} stops mid-sentence ("...{" ".join(ws[-3:])}"): finish the phrase or drop the last word')
    around = {w.lower() for k, t in fields if _LEADS.search(k) or re.search(r"suffix|after", k, re.I) for w in re.findall(r"[A-Za-z']+", t)}
    for k, t in fields:
        if re.search(r"option|words|choices", k, re.I):
            rep = [w for w in re.split(r"\s*,\s*", t) if w.strip().lower() in around]
            if rep:
                errs.append(f"{k} repeats words already on screen around it ({', '.join(rep)}): each option should complete the line differently")
    return errs
