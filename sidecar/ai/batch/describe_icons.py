"""Icon descriptions for search, written once by the model from each icon's name, Lucide tags and categories: what
the drawing shows and the everyday words people would search for it ("croissant": bakery, bread, breakfast...).
Cached by Node (ai-icon-words; seeded in the installer), read through ai/context/icon_words.py.
  uv run python app.py describe-icons          (describes icons that have no description yet)
  uv run python app.py describe-icons --all    (describes every icon again)"""

from __future__ import annotations

import time

from .. import prompts
from ..context import icons
from ..context.icon_words import CACHE, load
from ..core import node
from ..core.jobs import log
from ..core.llm import structured

BATCH = 15


def describe(redo: bool = False) -> int:
    s = icons._set()
    have = {} if redo else load()
    films = icons.film_set()  # the icons films show go first; the rest serve template icon slots
    todo = sorted((n for n in s["icons"] if n not in have), key=lambda n: n not in films)
    t0 = time.time()
    for i in range(0, len(todo), BATCH):
        names = todo[i : i + BATCH]
        lines = [f"- {n}: tags {s['icons'][n].split(', ', 1)[-1] if ', ' in s['icons'][n] else '-'}; categories {', '.join(s['categories'].get(n, [])) or '-'}" for n in names]
        one = {"type": "object", "required": ["depicts", "words"], "properties": {
            "depicts": {"type": "string", "maxLength": 60},
            "words": {"type": "array", "minItems": 5, "maxItems": 10, "items": {"type": "string", "maxLength": 30}},
        }}
        try:
            res = structured(
                "planner", task="icon-words", system=prompts.text("icon_words"),
                prompt="Icons:\n" + "\n".join(lines),
                schema={"type": "object", "required": names, "properties": {n: one for n in names}},
            )
        except Exception as e:  # one failed batch is retried on the next run
            log(f"icon words: batch {i // BATCH + 1} failed: {e}", "warn", topic="icons")
            continue
        for n in names:
            v = res.get(n) or {}
            have[n] = {"depicts": str(v.get("depicts", "")).strip()[:60], "words": [str(w).strip().lower()[:30] for w in v.get("words", []) if str(w).strip()][:10]}
        node.put(CACHE, {"version": s["version"], "icons": have})
        done = min(i + BATCH, len(todo))
        log(f"icon words: {done}/{len(todo)} ({(time.time() - t0) / done:.1f}s per icon)", topic="icons")
    return len(have)
