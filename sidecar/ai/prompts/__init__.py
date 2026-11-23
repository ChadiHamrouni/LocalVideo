"""Every prompt the models see, as plain files you can read and edit:

- *.md  system prompts and prompt sections (templates use {name} placeholders)
- looks.json  per look: the director's style hint and the MusicGen prompt
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DIR = Path(__file__).parent


@lru_cache(maxsize=None)
def text(name: str) -> str:
    return (DIR / f"{name}.md").read_text(encoding="utf-8").strip()


def render(name: str, **values: str) -> str:
    return text(name).format(**values)


@lru_cache(maxsize=None)
def looks() -> dict[str, dict[str, str]]:
    return json.loads((DIR / "looks.json").read_text(encoding="utf-8"))
