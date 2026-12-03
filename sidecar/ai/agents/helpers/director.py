"""Helpers for the director: length bounds, template fallbacks, scene lookups and library items shaped as templates."""

from __future__ import annotations

import math

from ... import prompts
from ...context import templates
from ...context.facts import SPOKEN_WPS
from ...context.helpers.text import clip
from ...models.scene import LIB
from ...models.project import Beat, Project, Scene



def brand_logo(p: Project, closing: bool, props: dict) -> str:
    """The user's logo on a brand card (a rule, like their CTA): the closing card always, a title card when its headline
    names the product. Logos are the images the vision model filed as one on import; "" when there is none."""
    logo = next((a["id"] for a in p["assets"] if a["kind"] == "image" and a.get("category") == "logo"), "")
    if not logo:
        return ""
    if closing:
        return logo
    product = (p["brief"].get("product") or "").strip().lower()
    return logo if product and product in str(props.get("headline", "")).lower() else ""


# One scene shows one visual, whose animation lives ~1.5-4 s. Past ~5 s the picture sits frozen under the voice,
# so a longer video gets more scenes, not longer lines.
SCENE_MAX_SEC = 5.0


def beat_bounds(duration: int) -> tuple[int, int]:
    """How many beats a video of this length gets (min, max)."""
    lo = max(3, math.ceil(duration / SCENE_MAX_SEC))
    hi = max(lo + 1, min(14, round(duration / 4)))
    return lo, hi


def fallback_block(purpose: str, used: list[str] | None = None) -> str:
    """A simple, always-fillable template for a beat whose visual failed (templates.json "fallback"): one that suits
    the beat's purpose first, one the video hasn't used when possible. A call to action gets the closing card."""
    blocks = templates.blocks()
    closing = next((b["id"] for b in blocks if b.get("closing")), "")
    if purpose == "cta" and closing:
        return closing
    simple = sorted((b for b in blocks if b["fallback"]), key=lambda b: purpose not in b["purposes"])  # stable: catalog order
    ids = [b["id"] for b in simple]
    return next((b for b in ids if b not in (used or [])), ids[0])


def values_at(v: object, path: str) -> list:
    """The values at a field path like "stats[].value" (the paths templates.json uses)."""
    out = [v]
    for part in path.split("."):
        key = part.removesuffix("[]")
        out = [x.get(key) for x in out if isinstance(x, dict)]
        if part.endswith("[]"):
            out = [y for x in out if isinstance(x, list) for y in x]
    return [x for x in out if x is not None]


def beat_of(s: Scene) -> Beat:
    """What a written scene is about, as the beat it was planned from."""
    return {"purpose": s["purpose"], "message": s["message"], "visual": s.get("visual") or ""}


def scene_index(p: Project, sid: str) -> int:
    for i, s in enumerate(p["scenes"]):
        if s["id"] == sid:
            return i
    raise ValueError("scene not found")


def total_duration(p: Project) -> float:
    """The scenes' lengths added up (transitions overlap, so the video plays a little shorter: context/helpers/timing.runtime)."""
    return sum(s["duration"] for s in p["scenes"])


def library_option(item: dict) -> dict:
    """A library animation as a router option."""
    return {"id": LIB + item["name"], "description": f"animation: {clip(item['description'], 150)}"}


def library_template(item: dict) -> dict:
    """A library animation shaped like a template for the fill step: its content variables become the props
    schema, its defaults the example. Committed as the "hf" block with {item, values}."""
    content = [v for v in item["variables"] if v.get("role") == "content"] or [v for v in item["variables"] if v["type"] == "string" and not v.get("role")]
    props: dict[str, dict] = {}
    for v in content:
        if v["type"] == "string":
            s: dict = {"type": "string", "maxLength": max(16, min(160, 2 * len(str(v.get("default") or ""))))}
        elif v["type"] in ("number", "boolean"):
            s = {"type": v["type"]}
        elif v["type"] == "enum" and v.get("options"):
            s = {"type": "string", "enum": [str(o) for o in v["options"]]}
        else:
            continue
        if v.get("description"):
            s["description"] = clip(v["description"], 120)
        props[v["id"]] = s
    defaults = {v["id"]: v.get("default") for v in content if v["id"] in props}
    # The example is the item's own sample content; its narration says those same words (nothing from another video).
    said = ". ".join(str(x).strip().rstrip(".") for x in defaults.values() if isinstance(x, str) and len(str(x).split()) >= 2)
    return {
        "id": "hf",
        "item": item["name"],
        "name": item["title"],
        "description": item["description"],
        "purposes": ["feature"],
        "schema": {"type": "object", "properties": props, "required": list(props)},
        "example": {
            "subject": "Sample", "about": "the sample content that ships with this animation",
            "message": f"Show {item['title'].lower()}", "props": defaults, "narration": f"{said}." if said else "Here it is, in one clear line.",
        },
    }


def transition_for(look: str, at: int, purpose: str) -> str:
    """How the scene at position `at` enters: the look's own transitions (prompts/looks.json), taken in turn so
    consecutive cuts differ; the closing call to action fades to black. The first scene has no incoming transition."""
    if purpose == "cta":
        return "fade-black"
    looks = prompts.looks()
    options = (looks.get(look) or looks["clean"]).transitions
    return options[at % len(options)]


def item_word_cap(item: dict) -> int:
    """Most words a narration line over a library animation may have: the animation plays once (its authored
    length) and many clear themselves at the end, so a longer line held the scene on an empty frame (measured on
    a real export: 3-4 s of background after logo, match-cut and word-swap items)."""
    return max(6, round((float(item.get("seconds") or 4) + 0.8) * SPOKEN_WPS))
