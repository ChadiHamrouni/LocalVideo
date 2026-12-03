"""A film without photos or clips shows its subject as icons: one set per video, chosen once (per-shot guesses put a
shrimp over "A GOLDEN GLOW"). A short call lists the concrete things the request is about (sourdough bread, an oven,
flour); each gets an icon only when the model's pick and code's ranking agree: no icon beats a wrong one."""

from __future__ import annotations

import re

from ... import prompts
from ...context import icons
from ...context.helpers.embed import dot, embed
from ...context.helpers.text import clip
from ...core.jobs import log
from ...core.llm import structured


def things(request: str) -> list[str]:
    """The concrete things a request is about, in plain nouns, from the request alone. Listed inside the big film plan,
    they drifted into shot language ("runner silhouette", "pixel outline") and props no one asked for ("hammer" in a
    bakery film), and the icons, true to those words, showed them."""
    try:
        v = structured(
            "planner", task="film-things", system=prompts.text("film_things"),
            prompt=f'Request: """{clip(request, 600)}"""',
            schema={"type": "object", "required": ["things"], "properties": {"things": {
                "type": "array", "minItems": 6, "maxItems": 8, "items": {"type": "string", "maxLength": 24}}}},
        )
    except Exception as e:
        log(f"film things: none ({e})", "warn", topic="film")
        return []
    # An icon draws a thing, never a number, price or address ("$5,000", "example.org", "12" from "May 12").
    return list(dict.fromkeys(t.strip().lower() for t in v.get("things") or [] if t.strip() and not re.search(r"[\d$%@/]|\.\w", t)))[:8]


def confirm_icons(found: list[str], request: str) -> dict[str, tuple[str | None, float, int]]:
    """thing -> (icon, similarity, its place in code's ranking from 1): code ranks the icons of things for each (keywords + meaning over ~1,000 described
    icons); one small call picks the best of each thing's 8. The caller refuses weak matches by similarity: offered a
    "none", the 4B model answered none for all 8 things of a game trailer (a castle, a knight, a controller)."""
    pool = icons.film_set()
    cands = {t: icons.ranked(t, 8, pool) for t in found}
    # Keyed by the things themselves, each listed with its own options: with keys thing1..thing8 the model slipped to
    # the next thing's list ("sword" -> castle, "castle" -> birdhouse).
    try:
        v = structured(
            "planner", task="film-icons", system=prompts.text("film_icons"),
            prompt=f'Request: """{clip(request, 400)}"""\n\nThings and their icon options:\n'
            + "\n".join(f'- "{t}": {", ".join(n for n, _ in cands[t])}' for t in found),
            schema={"type": "object", "required": found, "properties": {t: {"type": "string", "enum": [n for n, _ in cands[t]]} for t in found}},
        )
    except Exception as e:  # the ranking alone still gives every thing its best icon (gated by the caller)
        log(f"film icons: kept the best ranked ({e})", "warn", topic="film")
        v = {t: cands[t][0][0] for t in found if cands[t]}
    out: dict[str, tuple[str | None, float, int]] = {}
    for t in found:
        names = [n for n, _ in cands[t]]
        icon = v.get(t)
        out[t] = (icon, dict(cands[t])[icon], names.index(icon) + 1) if icon in names else (None, 0.0, 0)
    return out


def icon_palette(request: str) -> list[dict]:
    """The film's icons: [{thing, icon}], each icon of a different family, only where the pick and the ranking agree."""
    found = things(request)
    log(f"film things: {', '.join(found) or 'none'}", topic="film")
    if not found:
        return []
    palette: list[dict] = []
    for t, (icon, sim, rank) in confirm_icons(found, request).items():
        if not icon or not icons.agreed(sim, rank) or any(x["icon"].split("-")[0] == icon.split("-")[0] for x in palette):
            continue
        palette.append({"thing": t, "icon": icon})
    log("film icons: " + (", ".join(f"{x['thing']} -> {x['icon']}" for x in palette) or "none fit") + f" (of {len(found)} things)", topic="film")
    return palette


def icons_for_shots(plan: dict, palette: list[dict]) -> None:
    """Each picture shot shows the icon of the thing it is closest to (by meaning), each icon once, named under it.
    Picture shots beyond the palette become type cards (assembly gives them a line not yet on screen)."""
    pics = [s for s in plan["shots"][:-1] if s["kind"] != "type"]
    if not pics or not palette:
        return
    vec = dict(zip([x["thing"] for x in palette] + [s["photo"] or s["text"] or plan["title"] for s in pics],
                   embed([x["thing"] for x in palette] + [s["photo"] or s["text"] or plan["title"] for s in pics])))
    free = list(palette)
    on_cards = {s["text"].strip().lower() for s in plan["shots"] if s["kind"] == "type"}
    spare = [t for t in plan.get("taglines") or [] if t.strip() and t.strip().lower() not in on_cards]
    drop: list[dict] = []
    for s in pics:
        if free:
            best = max(free, key=lambda x: dot(vec[x["thing"]], vec[s["photo"] or s["text"] or plan["title"]]))
            free.remove(best)
            s["icon"], s["caption"] = best["icon"], best["thing"]
        elif spare:  # more picture shots than things with an icon: a line not yet on screen
            s["kind"], s["text"] = "type", spare.pop(0)
        else:
            drop.append(s)
    plan["shots"] = [s for s in plan["shots"] if not any(s is d for d in drop)]
