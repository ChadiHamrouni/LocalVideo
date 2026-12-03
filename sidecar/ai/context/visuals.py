"""Which visual shows a beat: every template and library animation a video could use (structure from Node:
frame, slots, the user's media and numbers, light/dark pages), ranked here by MEANING.

- kinds: what kind of visual each option is (templates.json for built-ins, the model's tags for library items), so
  the director first picks a kind among ~11 and then one of a few options of that kind (context/catalog.py);
- meaning: text-embedding similarity (the `ai.embedding` model in localreel.config.json) of the beat's pictured idea to each option's description;
- look: CLIP similarity of the idea to a rendered still of each library item (what a viewer sees), standardized;
- variety: numbered variants of one animation count once; the shortlist is diversified (MMR); options that look
  like visuals the video already uses are pushed down;
- fit: across kinds, animations under a minimum meaning are dropped (built-in templates stay as the fallback).
Calibrated on 34 ideas with item texts that include what each item shows: clear matches scored 0.662-0.742, wrong
ones ("a beating heart" -> a music beat item, a rocket launch -> an exit animation) up to 0.645; the 0.60-0.65 band
mixed weak good matches with the worst wrong ones, so it falls back to templates (a wrong animation looks worse)."""

from __future__ import annotations

import re
import time

import numpy as np

from ..core import node
from . import templates
from .helpers.embed import embed
from ..models.scene import LIB

MIN_FIT = 0.65
LOOK_WEIGHT = 0.03
MMR_LAMBDA = 0.72
NOVEL_FROM = 0.8
NOVEL_WEIGHT = 0.6

_looks: tuple[float, dict] = (0.0, {})
_tags: tuple[float, dict] = (0.0, {})


def family(name: str) -> str:
    return re.sub(r"-\d+$", "", name)


def item_tags() -> dict:
    global _tags
    if time.time() - _tags[0] > 30:
        _tags = (time.time(), node.get("/api/internal/registry/tags"))
    return _tags[1]


def _item_looks() -> dict:
    global _looks
    if time.time() - _looks[0] > 300:
        _looks = (time.time(), node.get("/api/internal/registry/looks"))
    return _looks[1]


def kind_of(option_id: str) -> str | None:
    """Kind of a template id, a library item name, or a library option id (`lib:<name>`)."""
    option_id = option_id.removeprefix(LIB)
    t = templates.template_kinds().get(option_id)
    if t:
        return t["kind"]
    return (item_tags().get(option_id) or {}).get("kind")


def _item_text(it: dict) -> str:
    shows = (item_tags().get(it["name"]) or {}).get("shows", "")
    return f"search_document: {it['title']}. {shows} {it['description']} Tags: {', '.join(it.get('tags') or [])}"


def _template_text(tid: str) -> str:
    m = templates._meaning()["templates"].get(tid, {})
    return f"search_document: {m.get('name', tid)}. {m.get('shows') or ''} {m.get('description', '')}"


def candidates(pid: str, *, closing: bool, numbers: bool, content: bool = True) -> dict:
    return node.get(f"/api/internal/visuals/candidates?project={pid}&closing={int(closing)}&numbers={int(numbers)}&content={int(content)}")


def kinds_available(pid: str, *, numbers: bool, closing: bool) -> list[dict]:
    """Every kind with how many options of it the video could use (only kinds with options are worth offering)."""
    c = candidates(pid, closing=closing, numbers=numbers)
    meaning = templates._meaning()["templates"]
    counts: dict[str, int] = {k: 0 for k in templates.kinds()}
    for t in c["templates"]:
        k = (meaning.get(t["id"]) or {}).get("kind")
        if k and (meaning.get(t["id"]) or {}).get("purposes"):
            counts[k] = counts.get(k, 0) + 1
    seen: set = set()
    for it in c["items"]:
        k = kind_of(it["name"])
        if k and family(it["name"]) not in seen:
            seen.add(family(it["name"]))
            counts[k] = counts.get(k, 0) + 1
    return [{"kind": k, "means": v, "options": counts.get(k, 0)} for k, v in templates.kinds().items()]


def find(pid: str, query: str, k: int, *, kind: str | None = None, numbers: bool = False, closing: bool = False,
         exclude: list[str] | None = None, used: list[str] | None = None) -> list[dict]:
    """The best k options for a beat: [{type: template|animation, id, kind, shows, numbers, score, item?}]."""
    c = candidates(pid, closing=closing, numbers=numbers)
    meaning = templates._meaning()["templates"]
    excl = {family(x) for x in exclude or []}
    tmpl = [t for t in c["templates"] if (meaning.get(t["id"]) or {}).get("purposes") and (not kind or meaning[t["id"]].get("kind") == kind)]
    items = [it for it in c["items"] if family(it["name"]) not in excl and (not kind or kind_of(it["name"]) == kind)]
    texts = [_template_text(t["id"]) for t in tmpl] + [_item_text(it) for it in items]
    if not texts:
        return []
    vecs = np.asarray(embed(texts + [f"search_query: {query}"]), dtype=np.float32)
    q, tv, iv = vecs[-1], vecs[: len(tmpl)], vecs[len(tmpl) : -1]
    looks = _item_looks()
    words = [w for w in re.split(r"[^a-z0-9]+", query.lower()) if len(w) > 2]
    look_z: dict[str, float] = {}
    have_looks = [it["name"] for it in items if it["name"] in looks]
    if have_looks:
        try:
            from ..media import see

            ql = see._text(query).numpy()
            xs = np.asarray([np.asarray(looks[n]["v"], dtype=np.float32) @ ql for n in have_looks])
            sd = float(xs.std()) or 1.0
            look_z = {n: float((x - xs.mean()) / sd) for n, x in zip(have_looks, xs)}
        except Exception:
            look_z = {}  # CLIP unavailable: meaning only
    used_v = [np.asarray(looks[n]["v"], dtype=np.float32) for n in used or [] if n in looks]

    cands: list[dict] = []
    for t, v in zip(tmpl, tv):
        m = meaning[t["id"]]
        cands.append({"type": "template", "id": t["id"], "kind": m.get("kind"), "shows": m.get("shows") or m.get("description", ""),
                      "description": m.get("description", ""), "numbers": t["numbers"], "score": float(v @ q), "vec": v, "fam": t["id"]})
    for it, v in zip(items, iv):
        s = float(v @ q)
        if not kind and s < MIN_FIT:
            continue
        terms = set(it.get("tags") or [])
        s += 0.04 * sum(1 for w in words if w in it["name"] or w in terms) + LOOK_WEIGHT * look_z.get(it["name"], 0.0)
        lv = np.asarray(looks[it["name"]]["v"], dtype=np.float32) if it["name"] in looks else None
        if lv is not None and used_v:
            s -= NOVEL_WEIGHT * max(0.0, max(float(u @ lv) for u in used_v) - NOVEL_FROM)
        tag = item_tags().get(it["name"]) or {}
        cands.append({"type": "animation", "id": it["name"], "kind": tag.get("kind"), "shows": tag.get("shows") or it["description"],
                      "description": it["description"], "numbers": it.get("numbers", False), "score": s, "item": it,
                      "vec": lv if lv is not None else v, "fam": family(it["name"])})
    best: dict[str, dict] = {}
    for x in cands:
        if x["fam"] not in best or best[x["fam"]]["score"] < x["score"]:
            best[x["fam"]] = x
    pool = sorted(best.values(), key=lambda x: -x["score"])[: max(40, k * 3)]
    picked: list[dict] = []
    while pool and len(picked) < k:
        def value(x: dict) -> float:
            sims = [float(x["vec"] @ p["vec"]) for p in picked if p["vec"].shape == x["vec"].shape]
            return MMR_LAMBDA * x["score"] - (1 - MMR_LAMBDA) * (max(sims) if sims else 0.0)
        i = max(range(len(pool)), key=lambda j: value(pool[j]))
        picked.append(pool.pop(i))
    return [{k2: v for k2, v in x.items() if k2 not in ("vec", "fam")} for x in picked]


def find_animations(pid: str, query: str, k: int = 6, exclude: list[str] | None = None) -> list[dict]:
    """Library animations for the agent's find_animation tool: every usable item that fits the frame (with or without
    content), by meaning plus exact name/tag words; items that take your own words come first on ties."""
    c = candidates(pid, closing=True, numbers=True, content=False)
    items = [it for it in c["items"] if it["name"] not in set(exclude or [])]
    if not items:
        return []
    vecs = np.asarray(embed([_item_text(it) for it in items] + [f"search_query: {query}"]), dtype=np.float32)
    q = vecs[-1]
    words = [w for w in re.split(r"[^a-z0-9]+", query.lower()) if len(w) > 2]
    scored = sorted(((float(v @ q) + 0.04 * sum(1 for w in words if w in it["name"] or w in set(it.get("tags") or [])) + (0.02 if it.get("content") else 0.0), it)
                     for it, v in zip(items, vecs[:-1])), key=lambda x: -x[0])
    return [it for _, it in scored[:k]]
