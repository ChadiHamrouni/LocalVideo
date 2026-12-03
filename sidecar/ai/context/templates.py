"""What the built-in templates MEAN, for the models: description, the beat purposes they suit, their visual kind,
what a viewer sees, a description of every field and a few-shot example (prompts/templates.json).

Node only knows a template's structure (field types, limits, required fields) and how to render it. Everything a
model reads about a template lives here, so the wording can change, grow or be rewritten without touching the
renderer, and Node never decides what a template is for."""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path

from ..core import node

FILE = Path(__file__).resolve().parent.parent / "prompts" / "templates.json"


@lru_cache(maxsize=1)
def _meaning() -> dict:
    return json.loads(FILE.read_text(encoding="utf-8"))


def meanings() -> dict[str, dict]:
    """Template id -> everything templates.json says about it."""
    return dict(_meaning()["templates"])


def kinds() -> dict[str, str]:
    """Visual kinds (id -> what it means), for the first step of choosing a visual."""
    return dict(_meaning()["kinds"])


def template_kinds() -> dict[str, dict]:
    """Template id -> {kind, shows} for the built-in templates."""
    return {k: {"kind": t.get("kind"), "shows": t.get("shows") or t.get("description", "")} for k, t in _meaning()["templates"].items()}


def _annotate(schema: dict, fields: dict[str, str], path: str = "") -> None:
    """Puts each field's description into a structural JSON Schema (paths like "steps[].label")."""
    if not isinstance(schema, dict):
        return
    if path and path in fields:
        schema["description"] = fields[path]
    for k, v in (schema.get("properties") or {}).items():
        _annotate(v, fields, f"{path}.{k}" if path else k)
    if isinstance(schema.get("items"), dict):
        _annotate(schema["items"], fields, f"{path}[]")
    for k in ("anyOf", "oneOf", "allOf"):
        for v in schema.get(k) or []:
            _annotate(v, fields, path)


def explain(b: dict) -> dict:
    """A Node block (id + structural schema) with its meaning added: what models are given."""
    m = _meaning()["templates"].get(b["id"], {})
    schema = copy.deepcopy(b.get("schema") or {})
    _annotate(schema, m.get("fields", {}))
    return {
        **b,
        "schema": schema,
        "name": m.get("name") or b.get("name") or b["id"],
        "description": m.get("description", ""),
        "purposes": m.get("purposes", []),
        "kind": m.get("kind"),
        "shows": m.get("shows") or m.get("description", ""),
        "example": m.get("example") or {"props": {}, "narration": ""},
        # How code treats it (see "_fields" in templates.json); Node adds the structure: closing, numbers, media, film.
        "media_category": m.get("media_category", ""),
        "icon_of_thing": bool(m.get("icon_of_thing")),
        "figures": m.get("figures", []),
        "fallback": bool(m.get("fallback")),
    }


def blocks() -> list[dict]:
    """Every pickable built-in template, structure from Node, meaning from here."""
    return [explain(b) for b in node.blocks()]


def block(block_id: str) -> dict:
    return explain(node.block(block_id))
