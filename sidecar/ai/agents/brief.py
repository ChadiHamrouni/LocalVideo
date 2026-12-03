"""The brief step: one free-text request -> a structured brief and the video's direction (what the user asked for
first, the model's choices for the rest), then a style (design, color, look) that fits it. Short schema-constrained calls."""

from __future__ import annotations

import re

from .. import prompts
from ..context.colors import COLOR_MOODS, theme_from_color
from ..context.designs import DESIGNS, pick_order
from ..context.helpers.text import flat, urls_in
from ..core import node
from ..core.llm import structured
from ..models.llm import BriefOut, DirectionOut



def _request(text: str) -> str:
    return f'Request:\n"""{text}"""'


def brief_from_prompt(prompt: str) -> dict:
    """One free-text request -> a structured brief using only what the user wrote, plus the video's direction."""

    def check(v: dict) -> tuple[dict, list[str]]:
        # A link or call to action is the user's to give: keep one only when the text has it, word for word.
        if v.get("url") and not urls_in(v["url"]) & urls_in(prompt):
            v["url"] = ""
        if v.get("cta") and flat(v["cta"]) not in flat(prompt):
            v["cta"] = ""
        return v, []

    brief = structured(
        "planner",
        task="brief",
        system=prompts.line("brief_system"),
        prompt=_request(prompt[:2000]),
        schema=BriefOut,
        check=check,
    )
    # The direction is its own short call: what the user asked for comes first, the model's choices fill the rest.
    # Its example is an unrelated request, so it teaches the shape of a direction, not its content.
    ex = prompts.data("direction_example")
    d = structured(
        "planner",
        task="direction",
        system=prompts.render("direction", scenes_can_show=prompts.text("scenes_can_show")),
        examples=[(_request(ex["request"]), ex["answer"])],
        prompt=_request(prompt[:2000]),
        schema=DirectionOut,
    )
    kind = d["kind"].strip().rstrip(".")
    return {**brief, "direction": f"{kind[:1].upper()}{kind[1:]}. {d['direction'].strip()}"[:500], "request": prompt[:4000]}


def style_from_brief(brief: dict, prompt: str, exclude_project: str | None = None) -> dict:
    """A design preset, a color and a look that fit the subject: a full theme (the user's own hex color wins when
    they give one). Presets used by the last two videos are not offered, so consecutive videos differ."""
    looks = prompts.looks()
    designs = pick_order(node.recent_designs(exclude_project))
    res = structured(
        "planner",
        task="style",
        system=prompts.line("style_system"),
        schema={
            "type": "object",
            "properties": {
                "evokes": {"type": "string", "maxLength": 120, "description": "the colors and mood this subject brings to mind, in a few words"},
                "design": {"type": "string", "enum": designs, "description": "the visual system that suits this subject and audience best"},
                "color": {"type": "string", "enum": list(COLOR_MOODS), "description": "the main color: the brand's color if the text names one, else the one that best matches 'evokes'"},
                "look": {"type": "string", "enum": list(looks)},
            },
            "required": ["evokes", "design", "color", "look"],
        },
        prompt=prompts.render(
            "style", product=brief["product"], description=brief["description"], tone=brief["tone"], direction=brief.get("direction", ""),
            words=prompt[:600], designs="\n".join(f"- {k}: {DESIGNS[k]['style']}" for k in designs),
            colors="\n".join(f"- {k}: {v}" for k, v in COLOR_MOODS.items()), looks="\n".join(f"- {k}: {v.style}" for k, v in looks.items()),
        ),
    )
    hexv = re.search(r"#[0-9a-fA-F]{6}\b", prompt)
    return {**(theme_from_color(hexv.group(0) if hexv else res["color"], res["design"]) or {}), "look": res["look"]}
