"""Icon descriptions for search, written once by the model from each icon's name, Lucide tags and categories: what
the drawing shows and the everyday words people would search for it ("croissant": bakery, bread, breakfast...).
Lucide's own tags are short keyword lists; a small embedding model could not get from "sourdough" to a croissant
with those alone. Written by ai/batch/describe_icons.py, cached by Node (ai-icon-words; seeded in the installer), read
by ai/context/icons.py."""

from __future__ import annotations


from ..core import node

BATCH = 15
CACHE = "/api/internal/ai-cache/icon-words"


def load() -> dict[str, dict]:
    """name -> {"depicts": str, "words": [str]}; empty if never written."""
    try:
        return (node.get(CACHE) or {}).get("icons", {})
    except Exception:
        return {}
