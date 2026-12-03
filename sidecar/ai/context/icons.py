"""Which icons suit a text. ~2,170 Lucide icons (prompts/icon-tags.json, built by scripts/build-icons.mjs: names, tags,
categories), each described once by the model (context/icon_words.py: what it shows + everyday search words).

Search is hybrid, as icon search engines do it: keywords (BM25 over the descriptions) and meaning (embeddings) rank
separately and are merged by reciprocal rank fusion. Films search only icons of *things* (food, sports, animals,
buildings... by Lucide's categories, base forms only): interface pieces (panels, carets, play buttons) never belong
on screen as a subject. `match` refuses when nothing fits well: a wrong icon is worse than none (PowerPoint's
Designer also shows icons only for concepts it has one for).

Vectors are cut to 256 dimensions (nomic-embed-text v1.5 is trained for it) and cached by Node (ai-icon-embeddings),
re-embedded per icon when its description changes."""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
from collections import Counter
from functools import lru_cache
from pathlib import Path

from ..core import node
from . import icon_words
from .helpers.embed import MODEL, dot, embed, embed_fresh, unit

FILE = Path(__file__).resolve().parent.parent / "prompts" / "icon-tags.json"
DIMS = 256
TAGS_USED = 8  # without a description: a few Lucide tags say what an icon shows; long lists ("direction, movement") blur it
RRF_K = 60
# Categories whose icons show a thing a viewer recognizes (Lucide's own categories). Not: development, text, layout,
# arrows, design, letters-digits, math, files, shapes, cursors, connectivity, notifications, accessibility.
THINGS = {
    "food-beverage", "sports", "gaming", "nature", "animals", "weather", "buildings", "home", "travel", "transportation",
    "people", "medical", "science", "tools", "devices", "finance", "shopping", "education", "sustainability", "photography",
    "multimedia", "navigation", "security", "time", "communication", "logistics", "emoji", "social", "charts", "ai", "mail",
    "account",
}
NOT_THINGS = {"layout", "cursors", "letters-digits"}
# Framed and state forms of another icon (circle-play, square-user, camera-off, mail-plus): interface forms. Only when
# the rest of the name is itself an icon: message-circle is the chat bubble, not a framed "message".
FRAME = re.compile(r"^(circle|square|badge|panel|chevron|arrow|between|carets?|align|text)-(.+)$")
STATE = re.compile(r"^(.+)-(off|plus|minus|x|check|dashed|dot|question-mark|alert|warning|search|pen|lock)(-\d)?$")
ALWAYS_UI = re.compile(r"dashed|zodiac-|^(arrow|chevron|align|panel|carets?|between)-")
# Calibrated by ai/evals/icons.py (labels in evals/cases/icons.json): a thing's best ranked icon is a match at or above
# MATCH_MIN; an icon the model confirmed for a thing must pass `agreed`.
# Ranking alone (60 labelled cases): at 0.72, 18 right / 7 wrong shown. Model-confirmed: at 0.64, 25 right / 4 wrong
# shown of 52 things (the model raised right-at-1 from 30 to 39 of 52); below, a thing is named in words instead.
MATCH_MIN = 0.72
# A model-confirmed icon is shown when the model's pick is among code's top AGREE_RANK and similar enough: the two
# signals disagree on most wrong picks (oven -> barrel while microwave ranked first), while right picks of short things
# score low on similarity alone (sourdough bread -> wheat, 0.56). On 59 labelled things: top 3 and >= 0.55 shows 28 right,
# 5 wrong; similarity >= 0.64 alone showed 25 right, 4 wrong.
AGREE_RANK = 3
AGREE_MIN = 0.55


def agreed(sim: float, rank: int) -> bool:
    return 0 < rank <= AGREE_RANK and sim >= AGREE_MIN

_index: dict | None = None
_lock = threading.Lock()


@lru_cache(maxsize=1)
def _set() -> dict:
    return json.loads(FILE.read_text(encoding="utf-8"))


def names() -> list[str]:
    return list(_set()["icons"])


@lru_cache(maxsize=1)
def film_set() -> frozenset[str]:
    """Icons of things, in their base form: what a film without photos may show."""
    cats, every = _set()["categories"], set(names())

    def variant(n: str) -> bool:
        f, s = FRAME.match(n), STATE.match(n)
        return bool(ALWAYS_UI.search(n) or (f and f.group(2) in every) or (s and s.group(1) in every))

    return frozenset(
        n for n in every
        if set(cats.get(n, [])) & THINGS and not set(cats.get(n, [])) & NOT_THINGS and not variant(n)
    )


def _doc(name: str, described: dict) -> str:
    d = described.get(name)
    if d and d.get("depicts"):
        return f"{name.replace('-', ' ')}: {d['depicts']}; {', '.join(d.get('words', []))}"
    tags = _set()["icons"][name].split(", ")[1 : TAGS_USED + 1]
    return f"{name.replace('-', ' ')}: {', '.join(tags)}"


STOP = set("a an the and or of to in on at for with from by is are be it its this that up down out into about one two three every some get good".split())


def _stem(w: str) -> str:
    """A crude stem, the same on both sides: shoes/shoe, running/runner/runners, baked/bakes/bake."""
    if len(w) <= 3:
        return w
    w = re.sub(r"ies$", "y", w)
    w = w[:-2] if re.search(r"(s|x|z|ch|sh)es$", w) else re.sub(r"(?<!s)s$", "", w)
    w = re.sub(r"(ing|ed)$", "", w) if len(w) > 4 else w
    w = re.sub(r"er$", "", w) if len(w) > 5 else w  # runner -> run, but water stays water
    w = re.sub(r"(.)\1$", r"\1", w)  # runn -> run
    return w[:-1] if len(w) > 3 and w.endswith("e") else w


def _tokens(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in STOP]


def _words(text: str) -> set[str]:
    return set(_tokens(text))


def _build() -> dict:
    """Vectors (embedded once per description, cached by Node) and the keyword index, for this process."""
    global _index
    with _lock:
        if _index is not None:
            return _index
        described = icon_words.load()
        docs = {n: _doc(n, described) for n in names()}
        key = {n: hashlib.sha1(d.encode()).hexdigest()[:12] for n, d in docs.items()}
        stamp = {"model": MODEL, "dims": DIMS}
        try:
            cached = node.get("/api/internal/ai-cache/icon-embeddings") or {}
        except Exception:
            cached = {}
        fresh = cached.get("stamp") == stamp
        vecs = {n: v for n, v in (cached.get("vectors") or {}).items() if fresh and (cached.get("docs") or {}).get(n) == key[n]}
        todo = [n for n in docs if n not in vecs]
        if todo:
            for n, v in zip(todo, embed_fresh([docs[n] for n in todo])):
                vecs[n] = unit(v, DIMS, 4)
            try:
                node.put("/api/internal/ai-cache/icon-embeddings", {"stamp": stamp, "docs": key, "vectors": vecs})
            except Exception:
                pass  # the vectors still serve this process
        tf = {n: Counter(_tokens(d)) for n, d in docs.items()}
        df = Counter(t for c in tf.values() for t in c)
        avg = sum(sum(c.values()) for c in tf.values()) / max(1, len(tf))
        idf = {t: math.log(1 + (len(tf) - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        _index = {"vecs": vecs, "tf": tf, "idf": idf, "avg": avg, "described": len(described)}
        return _index


def _bm25(q: list[str], c: Counter, idf: dict, avg: float, k1: float = 1.2, b: float = 0.75) -> float:
    n = sum(c.values()) or 1
    return sum(idf.get(t, 0.0) * c[t] * (k1 + 1) / (c[t] + k1 * (1 - b + b * n / avg)) for t in set(q) if t in c)


def ranked(text: str, k: int = 24, pool: frozenset[str] | set[str] | None = None, exclude: set[str] | frozenset[str] = frozenset()) -> list[tuple[str, float]]:
    """The k icons for the text, best first, with their meaning similarity (cosine). Keyword and meaning ranks are
    merged by reciprocal rank fusion. An "-off" icon (droplet-off: no water) only when the text says off/no/without."""
    ix = _build()
    negated = bool(re.search(r"\b(off|no|not|without|never|none)\b", text.lower()))
    cand = [n for n in (pool or ix["vecs"]) if n in ix["vecs"] and n not in exclude and (negated or not n.endswith("-off"))]
    q = unit(embed([text])[0], DIMS)
    cos = {n: dot(q, ix["vecs"][n]) for n in cand}
    qt = _tokens(text)
    kw = {n: _bm25(qt, ix["tf"][n], ix["idf"], ix["avg"]) for n in cand}
    by_cos = {n: r for r, n in enumerate(sorted(cand, key=lambda n: -cos[n]))}
    by_kw = {n: r for r, n in enumerate(sorted((n for n in cand if kw[n] > 0), key=lambda n: -kw[n]))}
    fused = {n: 1 / (RRF_K + by_cos[n]) + (1 / (RRF_K + by_kw[n]) if n in by_kw else 0.0) for n in cand}
    return [(n, cos[n]) for n in sorted(cand, key=lambda n: -fused[n])[:k]]


def pick(text: str, k: int = 24, exclude: set[str] | frozenset[str] = frozenset(), pool: frozenset[str] | set[str] | None = None) -> list[str]:
    """The k icons for the text, best first."""
    return [n for n, _ in ranked(text, k, pool, exclude)]


def match(text: str, pool: frozenset[str] | set[str] | None = None, exclude: set[str] | frozenset[str] = frozenset()) -> str | None:
    """The one icon for a concrete thing ("sourdough loaf"), or None when no icon fits it well."""
    top = ranked(text, 1, pool, exclude)
    return top[0][0] if top and top[0][1] >= MATCH_MIN else None


def narrow_schema(schema: dict, text: str, k: int = 30, pool: frozenset[str] | set[str] | None = None) -> dict:
    """Every "icon" field of a template's schema (anywhere inside it) offers only the k icons nearest the text."""
    options: list[str] | None = None

    def walk(s: dict) -> None:
        nonlocal options
        if not isinstance(s, dict):
            return
        for key, v in (s.get("properties") or {}).items():
            if key == "icon" and isinstance(v, dict) and "enum" in v:
                options = options or pick(text, k, pool=pool)
                v["enum"] = options
            else:
                walk(v)
        if isinstance(s.get("items"), dict):
            walk(s["items"])

    walk(schema)
    return schema
