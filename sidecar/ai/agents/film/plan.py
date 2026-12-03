"""The film's shot list: one schema-constrained call writes ~6-12 *different* shots in the acts of the film's structure,
each with a kind (photo / kinetic type / collage), a camera move, on-screen words, a transition and a length in beats.
PlanRepair then enforces the editing rules in code (no repeats, story order, the title only on the end card, quotas)."""

from __future__ import annotations

import re

from ... import prompts
from ...context import vocab
from ...context.colors import COLOR_MOODS
from ...context.designs import DESIGNS, pick_order
from ...context.facts import brief_text
from ...context.helpers.text import clip
from ...core import node
from ...core.llm import structured
from ...models.project import Project
from ..helpers.film import clean_desc, join_short_lines, says_title, word_list
from ...models.film import Narrator, Structure

# A shot code adds (a filler for an act that shows nothing, a picture between two type cards).
FILLER = {"kind": "photo", "photo": "", "camera": "dolly-in", "text": "", "text_style": "none", "type_style": "slam", "transition": "cut", "beats": 2}
LOUD = ("flash", "glitch")  # transitions that wear out fast
EMPTY = ("none", "n/a", "null", "empty", "-", "no text", "no photo")  # what small models write into fields they mean to leave empty


def media_menu(p: Project) -> str:
    """What the planner is told about the project's own photos and clips (the film can show only these)."""
    media = [a for a in p["assets"] if a["kind"] in ("image", "video")]
    if not media:
        return prompts.line("film_no_media")
    rows = "; ".join(f'{"clip" if a["kind"] == "video" else "photo"}: {clip(a.get("caption") or "no description", 60)}' for a in media[:12])
    return prompts.line("film_media", n=len(media), rows=rows)


def plan_schema(structure: Structure, n_lo: int, n_hi: int, look: str | None, vo_lines: int = 0, designs: list[str] | None = None) -> dict:
    """Cameras, styles and transitions are the renderer's own (context/vocab.py); looks are the ones prompts/looks.json
    describes; acts are the film's structure. The "title" type style is the end card's, which code makes."""
    shot = {
        "type": "object",
        "properties": {
            "act": {"type": "string", "enum": structure.ids},
            "kind": {"type": "string", "enum": ["photo", "type", "collage"]},
            "photo": {"type": "string", "maxLength": 50, "description": "what the photo shows, 2-5 plain words (empty for type)"},
            "camera": {"type": "string", "enum": vocab.cameras()},
            "text": {"type": "string", "maxLength": 40, "description": "on-screen words, 0-5 words"},
            "text_style": {"type": "string", "enum": vocab.text_styles()},
            "type_style": {"type": "string", "enum": [t for t in vocab.type_styles() if t != "title"]},
            "transition": {"type": "string", "enum": list(vocab.transitions())},
            "beats": {"type": "integer", "minimum": 1, "maximum": 8},
        },
        "required": ["act", "kind", "photo", "camera", "text", "text_style", "type_style", "transition", "beats"],
    }
    return {
        "type": "object",
        "properties": {
            "look": {"type": "string", "enum": [look] if look else list(prompts.looks())},
            **({"design": {"type": "string", "enum": designs, "description": "the visual system (type, light or dark, palette)"}} if designs else {}),
            "title": {"type": "string", "minLength": 2, "maxLength": 32, "description": "the product or film title for the end card"},
            "taglines": {"type": "array", "minItems": 3, "maxItems": 6, "description": "distinct 2-4 word on-screen taglines for the type shots (not the title)",
                         "items": {"type": "string", "maxLength": 32}},
            "color": {"type": "string", "enum": [*COLOR_MOODS, "white"], "description": "the brand or mood color"},
            "shots": {"type": "array", "minItems": n_lo, "maxItems": n_hi, "items": shot},
            **({"voiceover": {"type": "array", "minItems": max(3, vo_lines - 1), "maxItems": vo_lines + 1, "description": "the narrator's lines in order; the last is only the title",
                              "items": {"type": "string", "maxLength": 120}}} if vo_lines else {}),
        },
        "required": ["look", *(["design"] if designs else []), "title", "taglines", "color", "shots", *(["voiceover"] if vo_lines else [])],
    }


class PlanRepair:
    """The editing rules code enforces on the model's shot list. Used as the plan call's check: returns the repaired
    plan and what the model must redo (only too few different shots; everything else is fixed here)."""

    def __init__(self, structure: Structure, n_lo: int):
        self.structure, self.n_lo = structure, n_lo

    def __call__(self, plan: dict) -> tuple[dict, list[str]]:
        title = plan["title"].strip()
        shots = self.distinct(plan["shots"], title)
        errs = [f"write at least {self.n_lo} different shots and never repeat a shot"] if len(shots) < 4 else []
        shots = self.fill_acts(shots)
        shots.sort(key=lambda s: self.structure.order(s["act"]))  # story order, stable within an act
        self.vary(shots, title)
        self.words(plan, shots, title)
        # Narrator lines carry the story: 6+ words each (the last one is just the title). A short line is joined to its
        # neighbour in code rather than sent back: a retry that writes another short line used to fail the whole film.
        vo = [x for x in plan.get("voiceover") or [] if x.strip()]
        if vo:
            plan["voiceover"] = join_short_lines(vo[:-1]) + vo[-1:]
        self.rhythm(plan, shots)
        # End on the title card (the only place the title appears), after a white flash.
        shots.append({**FILLER, "kind": "type", "text": title, "text_style": "slam", "type_style": "title", "transition": "flash", "beats": 4, "act": self.structure.last})
        plan["shots"] = shots
        return plan, errs

    def distinct(self, shots: list[dict], title: str) -> list[dict]:
        """Every shot in a known act, its fields cleaned, the title kept off it, and each shot shown once."""
        out: list[dict] = []
        seen: set[tuple] = set()
        for s in shots:
            s["act"] = s.get("act") if s.get("act") in self.structure.ids else self.structure.fallback
            s["photo"] = clean_desc(s.get("photo", ""))
            # Small models write "none"/"n/a" into fields they mean to leave empty, or echo a field ("text_style none" was
            # shown on screen): on-screen words never hold a field name.
            if s["photo"].strip().lower() in EMPTY:
                s["photo"] = ""
            if s["text"].strip().lower() in EMPTY or re.search(r"\b[a-z]+_[a-z]+\b", s["text"]):
                s["text"] = ""
                if s["kind"] != "type":
                    s["text_style"] = "none"
            if s["kind"] != "type" and not s["photo"].strip():
                s["photo"] = title
            # The title belongs to the end card only (added last): saying it mid-film spends the reveal.
            if says_title(s["text"], title):
                if s["kind"] == "type":
                    continue
                s["text"], s["text_style"] = "", "none"
            # Small models pad a long list by copying it: every shot must show something new.
            key = (s["kind"], " ".join(word_list(s["text"] if s["kind"] == "type" else s["photo"])))
            if key[1] and key in seen:
                continue
            seen.add(key)
            out.append(s)
        return out

    def fill_acts(self, shots: list[dict]) -> list[dict]:
        """An act that must show something (the subject in action, the reveal) gets its filler shots when the plan
        pictures nothing there."""
        for act in self.structure.acts:
            if act.picture and not any(s["act"] == act.id and s["kind"] == "photo" for s in shots):
                have = {" ".join(word_list(s["photo"])) for s in shots}
                new = [f for f in act.picture if " ".join(word_list(f.photo)) not in have] or list(act.picture[:1])
                shots += [{**FILLER, **f.model_dump(exclude_none=True), "act": act.id} for f in new]
        return shots

    @staticmethod
    def vary(shots: list[dict], title: str) -> None:
        """Variety is a rule of editing, enforced in code: no camera move twice in a row, no wall of type, no camera
        move on more than ~22% of shots, flashes/glitches on at most 30% of cuts."""
        cameras = vocab.cameras()
        for i in range(1, len(shots)):
            if shots[i]["camera"] == shots[i - 1]["camera"]:
                shots[i]["camera"] = cameras[(cameras.index(shots[i]["camera"]) + 3 + i) % len(cameras)]
            if shots[i]["kind"] == "type" and shots[i - 1]["kind"] == "type":
                shots[i]["kind"] = "photo"
                shots[i]["photo"] = shots[i]["photo"] or shots[i - 1]["photo"] or title
        cap = max(2, -(-len(shots) * 22 // 100))
        used: dict[str, int] = {}
        for i, x in enumerate(shots):
            if used.get(x["camera"], 0) >= cap:
                options = sorted((c for c in cameras if c != (shots[i - 1]["camera"] if i else "")), key=lambda c: (used.get(c, 0), (cameras.index(c) * 7 + i) % len(cameras)))
                x["camera"] = options[0]
            used[x["camera"]] = used.get(x["camera"], 0) + 1
        loud = [i for i, x in enumerate(shots) if x["transition"] in LOUD]
        for j, i in enumerate(loud):
            if j >= max(2, len(shots) * 3 // 10) or (j % 2 == 1):
                shots[i]["transition"] = "cut"

    @staticmethod
    def words(plan: dict, shots: list[dict], title: str) -> None:
        """On-screen words: each line appears once (type cards and words over footage), never the title."""
        tags = [t.strip() for t in plan.get("taglines") or [] if t.strip() and not says_title(t, title)]
        seen_txt: set[str] = set()
        for s in shots:
            t = s["text"].strip().lower()
            if s["kind"] == "type":
                if not t or t in seen_txt:
                    fresh = next((x for x in tags if x.lower() not in seen_txt), "")
                    if fresh:
                        s["text"] = fresh
                    else:  # nothing new to say: show footage instead
                        s["kind"], s["text"], s["text_style"] = "photo", "", "none"
                        s["photo"] = s["photo"] or "the subject in action"
                        continue
            elif t and t in seen_txt:
                s["text"], s["text_style"] = "", "none"
                continue
            if s["text"].strip():
                seen_txt.add(s["text"].strip().lower())

    def rhythm(self, plan: dict, shots: list[dict]) -> None:
        """Accents, a typographic beat now and then, a collage in long films, footage first, chapter breaks only
        between acts."""
        # Section accents: a run of identical transitions gets the look's accent every few shots (looks.json film.accents).
        accents = prompts.looks()[plan["look"]].film.accents
        if len({x["transition"] for x in shots}) <= 2:
            for i in range(3, len(shots), 4):
                shots[i]["transition"] = accents[(i // 4) % len(accents)]
        # A typographic beat every ~5 shots, one collage per ~10, if the model wrote none.
        cards = [t for t in prompts.film().rhythm.type_cards if t in vocab.type_styles()]
        if not any(x["kind"] == "type" for x in shots[:-1]):
            for i in range(4, len(shots) - 1, 5):
                tag = next((t for t in plan.get("taglines") or [] if t.strip() and t.strip().lower() not in {x["text"].strip().lower() for x in shots}), "")
                if not tag:
                    break
                shots[i]["kind"] = "type"
                shots[i]["text"] = tag
                shots[i]["type_style"] = cards[(i // 5) % len(cards)]
        if not any(x["kind"] == "collage" for x in shots) and len(shots) >= 10:
            shots[len(shots) // 2]["kind"] = "collage"
        # Open on footage, never on a text card (and the music's intro before its first beat plays over it).
        if shots and shots[0]["kind"] != "photo":
            j = next((i for i, x in enumerate(shots) if x["kind"] == "photo"), None)
            if j is not None:
                shots[0], shots[j] = shots[j], shots[0]
        # Fade to black is a chapter break: only between acts (mid-act it stops the film dead).
        for i in range(1, len(shots)):
            if shots[i]["transition"] == "fade-black" and shots[i]["act"] == shots[i - 1]["act"]:
                shots[i]["transition"] = "dissolve"


def write_plan(p: Project, request: str, seconds: int, structure: Structure, voice: Narrator | None, fixed_look: str | None) -> dict:
    """The shot list for one film: the model writes it in one call, PlanRepair makes it follow the editing rules."""
    # Different shots the model writes (code cuts each into 1-3 cuts). Asking a 4B model for ~20 made it
    # write 10 and copy them to reach the count.
    n = max(6, min(12, round(seconds / 3.3)))
    n_lo, n_hi = max(5, n - 2), n + 3
    vo_lines = max(4, min(9, round(seconds / 4.3))) if voice else 0
    designs = pick_order(node.recent_designs(p["id"]))
    looks = prompts.looks()
    return structured(
        "planner",
        task="film-shots",
        system=prompts.text("film_director"),
        prompt=prompts.render(
            "film_plan", request=request, media=media_menu(p), facts=clip(brief_text(p), 600), seconds=seconds, n=n,
            n_acts=len(structure.acts), acts="\n".join(a.prompt_line() for a in structure.acts),
            looks=prompts.line("film_fixed_look", look=fixed_look, style=looks[fixed_look].style) if fixed_look
            else "\n".join(f"- {k}: {v.style}" for k, v in looks.items()),
            designs="\n".join(f"- {k}: {DESIGNS[k]['style']}" for k in designs), colors="\n".join(f"- {k}: {v}" for k, v in COLOR_MOODS.items()),
            shot_kinds=prompts.text("film_shots"),
            voiceover=prompts.line("film_voiceover", n=vo_lines, style=voice.lines) if voice else prompts.line("film_no_voiceover"),
        ),
        schema=plan_schema(structure, n_lo, n_hi, fixed_look, vo_lines, designs),
        check=PlanRepair(structure, n_lo),
    )
