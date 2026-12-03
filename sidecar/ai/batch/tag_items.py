"""Catalog tagging: what KIND of visual each library item is and what a viewer sees in it, written once by the
model from the item's own description and content slots, cached by Node (src/backend/catalog/tags.ts).

The director then picks a kind first (~11 choices, which a small model does reliably) and code filters items
by structure; text similarity only orders items inside a kind.
  uv run python app.py tag-items          (tags items that have no tags yet)
  uv run python app.py tag-items --all    (re-tags every item)"""

from __future__ import annotations

from .. import prompts
from ..context import templates
from ..core import node
from ..core.jobs import log
from ..core.llm import structured

BATCH = 5


def _batch_prompt(items: list[dict]) -> str:
    out = []
    for it in items:
        slots = it["slots"]
        holds = ", ".join(x for x in [
            f"{slots['texts']} text fields" if slots["texts"] else "",
            f"a list of {slots['list']}" if slots["list"] else "",
            f"{slots['images']} images" if slots["images"] else "",
            "chart data" if slots["data"] else "",
        ] if x) or "no text"
        out.append(f"- {it['name']}: {it['title']}. {it['description'][:420]} (tags: {', '.join(it['tags'][:8])}; holds {holds})")
    return "\n".join(out)


def tag_items(redo: bool = False) -> int:
    kinds: dict[str, str] = templates.kinds()
    items = node.get("/api/internal/registry/content-items")
    have = {} if redo else node.get("/api/internal/registry/tags")
    todo = [it for it in items if it["name"] not in have]
    system = prompts.line("catalog_system", kinds="\n".join(f"- {k}: {v}" for k, v in kinds.items()))
    saved = 0
    for i in range(0, len(todo), BATCH):
        batch = todo[i : i + BATCH]
        names = [b["name"] for b in batch]

        def check(v: dict, names=names) -> tuple[dict, list[str]]:
            got = [x["name"] for x in v["items"]]
            missing = [n for n in names if n not in got]
            return v, [f"tag every template exactly once; missing: {', '.join(missing)}"] if missing else []

        res = structured(
            "planner",
            task="tag-items",
            system=system,
            schema={"type": "object", "required": ["items"], "properties": {"items": {"type": "array", "minItems": len(batch), "maxItems": len(batch), "items": {
                "type": "object", "required": ["name", "kind", "shows", "energy"],
                "properties": {
                    "name": {"type": "string", "enum": names},
                    "kind": {"type": "string", "enum": list(kinds)},
                    "shows": {"type": "string", "maxLength": 120},
                    "energy": {"type": "string", "enum": ["calm", "punchy"]},
                }}}}},
            prompt="Templates:\n" + _batch_prompt(batch),
            check=check,
        )
        tags = {x["name"]: {"kind": x["kind"], "shows": x["shows"].strip()[:200], "energy": x["energy"]} for x in res["items"] if x["name"] in names}
        saved = node.put("/api/internal/registry/tags", tags)["saved"]
        log(f"tagged {min(i + BATCH, len(todo))}/{len(todo)}", topic="catalog")
    return saved

