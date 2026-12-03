"""The plan of a narrated video: beats in the order its direction calls for (outline), long beats split in two, then
the visual for each beat in two small choices (a kind, then one of a few visuals of that kind code filtered by structure)."""

from __future__ import annotations

import json
import math

from .. import prompts
from ..context import icons, templates, visuals
from ..models.scene import LIB
from ..context.facts import asset_list, brief_text
from ..context.helpers.text import flat, foreign_chars, numbers_in
from ..core.jobs import log
from ..core.llm import structured
from .helpers.director import (
    SCENE_MAX_SEC, beat_bounds, fallback_block, library_option,
)
from ..models.project import Beat, Project

SYSTEM = prompts.text("director")
# What a scene can be made of (the template catalog and the animation library), so plans picture things that exist.
SCENES_CAN_SHOW = prompts.text("scenes_can_show")
ROUTER_OPTIONS = 6  # how many visuals the router chooses between


class Planner:
    """Plans one project's narrated video: the outline of beats, long beats split in two, and the visual of each beat."""

    def __init__(self, p: Project):
        self.p = p

    def outline(self) -> list[Beat]:
        """Beats in the order the video's direction calls for. Labels say what each beat does; they impose no structure.
        The one rule from code: a call to action the user gave closes the video (and none is made up)."""
        p = self.p
        lo, hi = beat_bounds(p["brief"]["durationSec"])
        # The model writes the beats the content holds (a 4B model asked for ~36 copies its list); code splits beats after.
        need = lo
        lo = min(lo, max(3, math.ceil(p["brief"]["durationSec"] / (2 * SCENE_MAX_SEC))))
        cta = (p["brief"].get("cta") or "").strip()
        # Alphabetical: a list in story order read as a template, and the model walked it top to bottom.
        purposes = prompts.data("purposes")
        labels = sorted(x for x in purposes if x != "cta" or cta)
        schema = {
            "type": "object",
            "properties": {
                "beats": {
                    "type": "array",
                    "minItems": lo,
                    "maxItems": hi,
                    "items": {
                        "type": "object",
                        "properties": {
                            # The point first, then its label: the direction drives the beats, labels only describe them.
                            "message": {"type": "string", "minLength": 8, "maxLength": 140, "description": "the single point this beat makes, one sentence"},
                            "visual": {
                                "type": "string", "minLength": 6, "maxLength": 90,
                                "description": "the picture for this beat, in your own words: what moves on screen and what it shows "
                                "(e.g. 'the question slams in, word by word', 'three ingredients drop in as cards')",
                            },
                            "purpose": {"type": "string", "enum": labels, "description": "the label that best says what this beat does"},
                        },
                        "required": ["message", "visual", "purpose"],
                    },
                }
            },
            "required": ["beats"],
        }

        def repair(v: dict) -> tuple[dict, list[str]]:
            beats = v["beats"]
            # Small models reach a beat count by copying their list: every beat must say something new.
            seen: set[str] = set()
            repeats = []
            for i, b in enumerate(beats, 1):
                key = flat(b["message"])
                if key in seen:
                    repeats.append(i)
                seen.add(key)
            if repeats:
                return {"beats": beats}, [
                    f"beats {', '.join(map(str, repeats[:8]))} repeat earlier beats. Every beat must say something new; write fewer beats instead"
                ]
            odd = foreign_chars(json.dumps(beats, ensure_ascii=False), brief_text(p))
            if odd:
                return {"beats": beats}, [f"write only in the request's language and script; remove: {odd}"]
            if cta and beats and beats[-1]["purpose"] == "cta":
                beats[-1]["message"] = cta  # the user's own call to action, word for word
            if cta and (not beats or beats[-1]["purpose"] != "cta"):
                if len(beats) >= hi:
                    beats.pop()
                beats.append({"purpose": "cta", "message": cta, "visual": prompts.line("cta_visual")})
            return {"beats": beats}, []

        res = structured(
            "planner",
            task="outline",
            system=SYSTEM,
            schema=schema,
            check=repair,
            prompt=prompts.render(
                "outline", brief=brief_text(p), assets=asset_list(p), seconds=p["brief"]["durationSec"], lo=lo, hi=hi, scenes_can_show=SCENES_CAN_SHOW,
                media_note=prompts.line("outline_media_note") if p["assets"] else "", labels="\n".join(f"- {k}: {purposes[k]}" for k in labels),
                cta_note=prompts.line("outline_cta_note") if cta else "",
            ),
        )
        beats: list[Beat] = res["beats"]
        # Too few beats for the length: the richest ones become two beats in a row (never the closing beat).
        extra = need - len(beats)
        if extra > 0:
            order = sorted(range(len(beats) - 1), key=lambda i: -len(beats[i]["message"]))[:extra]
            out: list[Beat] = []
            for i, b in enumerate(beats):
                out += self.split(b) if i in order else [b]
            beats = out
        return beats


    def split(self, beat: Beat) -> list[Beat]:
        """One beat as two short beats in a row (what happened, then what it changed), so long videos keep moving."""
        p = self.p
        part = {
            "type": "object",
            "properties": {
                "message": {"type": "string", "minLength": 8, "maxLength": 140, "description": "one sentence"},
                "visual": {"type": "string", "minLength": 6, "maxLength": 90, "description": "the picture for it, different from the other half"},
            },
            "required": ["message", "visual"],
        }
        try:
            r = structured(
                "planner",
                task="split",
                system=SYSTEM,
                schema={"type": "object", "properties": {"first": part, "second": part}, "required": ["first", "second"]},
                check=lambda v: (v, [f"write only in the request's language and script; remove: {o}"] if (o := foreign_chars(json.dumps(v, ensure_ascii=False), brief_text(p))) else []),
                prompt=prompts.render("split", brief=brief_text(p), message=beat["message"], scenes_can_show=SCENES_CAN_SHOW),
            )
        except Exception as e:
            log(f"split skipped: {e}", "warn", topic="plan")
            return [beat]
        return [{**beat, "message": r["first"]["message"], "visual": r["first"]["visual"]},
                {**beat, "message": r["second"]["message"], "visual": r["second"]["visual"]}]


    def _fields(self, beat: Beat) -> dict:
        """What both visual choices are told about the video and the beat."""
        p = self.p
        return {"product": p["brief"]["product"], "direction": p["brief"].get("direction", ""), "purpose": beat["purpose"], "message": beat["message"],
                "visual": beat.get("visual") or "(open)", "assets": asset_list(p)}


    def choose_kind(self, beat: Beat, used: list[str], has_numbers: bool, last: bool) -> str | None:
        """Step 1 of the visual choice: what KIND of visual shows this beat (a headline, a list, a flow, a chart, the
        product's interface...). ~11 choices a small model gets right, instead of one pick among ~150 visuals. Only
        kinds with something usable are offered, and no kind three times in a row (an editing rule, in code)."""
        p = self.p
        kinds = visuals.kinds_available(p["id"], numbers=has_numbers, closing=last)
        recent = [visuals.kind_of(u) for u in used[-2:]]
        offered = [k for k in kinds if k["options"] > 0]
        if len(recent) == 2 and recent[0] and recent[0] == recent[1]:
            offered = [k for k in offered if k["kind"] != recent[0]] or offered
        if not offered:
            return None
        if len(offered) == 1:
            return offered[0]["kind"]
        res = structured(
            "router",
            task=f"kind:{beat['purpose']}",
            system=prompts.line("kind_system"),
            schema={"type": "object", "required": ["reason", "kind"], "properties": {
                "reason": {"type": "string", "maxLength": 120, "description": "one short reason"},
                "kind": {"type": "string", "enum": [k["kind"] for k in offered]}}},
            prompt=prompts.render(
                "choose_kind", **self._fields(beat), recent=", ".join(k for k in recent if k) or "none yet",
                kinds="\n".join(f"- {k['kind']}: {k['means']}" for k in offered),
            ),
        )
        return res["kind"]


    def choose_block(self, beat: Beat, used: list[str], last: bool = False) -> str:
        """A built-in template or a library animation (`lib:<name>`) for one beat, in two small choices: the kind of
        visual (choose_kind), then one of a few visuals of that kind that fit the video's content (code filters by
        structure: slots, the user's images and numbers, light/dark), ordered by meaning and look and diversified.
        `used`: the visuals already in the video, in order. A visual is not repeated while unused ones fit the beat."""
        p = self.p
        has_numbers = bool(numbers_in(brief_text(p)))
        kind = self.choose_kind(beat, used, has_numbers, last)
        # Order by the picture the director imagined for the beat (its topic words would match items about the same
        # topic, not visuals that show it); older scenes without one fall back to the message.
        used_items = [x[len(LIB):] for x in used if x.startswith(LIB)]
        found = visuals.find(p["id"], beat.get("visual") or f"{beat['purpose']}: {beat['message']}", 16, kind=kind, numbers=has_numbers,
                             closing=last, exclude=used_items, used=used_items)
        log(f"visual for '{beat['message'][:50]}': kind {kind}, {len(found)} options", topic="plan")
        blocks = {b["id"]: b for b in templates.blocks()}
        options: list[dict] = []
        for v in found:
            if v["numbers"] and not has_numbers:  # nothing honest to count
                continue
            if v["type"] == "animation":
                options.append({**library_option(v["item"]), "description": f"animation: {v.get('shows') or v['description']}"})
                continue
            b = blocks.get(v["id"])
            if not b:
                continue
            # A template that shows the user's media only when they have media it can draw (Node: the kinds it draws; the
            # meaning file: the category it is for, like photos).
            if b["media"] and not any(a["kind"] in b["media"] and (not b["media_category"] or a.get("category") == b["media_category"]) for a in p["assets"]):
                continue
            # An icon of a thing only when one fits the beat (a mood like "pure determination" has none).
            if b["icon_of_thing"] and not icons.match(beat.get("visual") or beat["message"], pool=icons.film_set()):
                continue
            options.append({"id": b["id"], "description": v.get("shows") or b["description"]})
        # Variety: a visual already in the video is offered again only when nothing unused fits the beat. A template that
        # shows the user's media shows a different picture each time, so it stays fresh while some of their media is
        # unshown (seen: one app-demo scene, then stock animations in place of six of the user's seven screen recordings).
        def shows_media(bid: str) -> bool:
            return bool(blocks.get(bid, {}).get("media"))

        media_left = sum(1 for a in p["assets"] if a["kind"] in ("image", "video")) - sum(1 for u in used if shows_media(u))
        fresh = [b for b in options if b["id"] not in used or (media_left > 0 and shows_media(b["id"]))]
        options = (fresh or [b for b in options if not used or b["id"] != used[-1]] or options)[:ROUTER_OPTIONS]
        if len(options) == 1:
            return options[0]["id"]
        if not options:
            return fallback_block(beat["purpose"], used)
        ids = [b["id"] for b in options]
        res = structured(
            "router",
            task=f"template:{beat['purpose']}",
            system=prompts.line("block_system"),
            schema={
                "type": "object",
                "properties": {"reason": {"type": "string", "maxLength": 120, "description": "one short reason"}, "block": {"type": "string", "enum": ids}},
                "required": ["reason", "block"],
            },
            prompt=prompts.render("choose_block", **self._fields(beat), visuals="\n".join(f"- {b['id']}: {b['description']}" for b in options)),
        )
        return res["block"]
