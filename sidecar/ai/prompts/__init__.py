"""Every prompt the models see, as plain files you can read and edit:

- *.md         system prompts and prompt templates ({name} placeholders)
- lines.json   one-line system prompts and short instructions ({name} placeholders)
- *.json       described option sets the models choose from (looks, purposes, film formats, narrators, look problems)
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from ..models.film import FilmOptions, Look, drop_notes

DIR = Path(__file__).parent


@lru_cache(maxsize=None)
def text(name: str) -> str:
    return (DIR / f"{name}.md").read_text(encoding="utf-8").strip()


def render(name: str, /, **values: object) -> str:
    return text(name).format(**values)


@lru_cache(maxsize=None)
def data(name: str):
    """A JSON file of this folder (`looks`, `purposes`, ...). Keys starting with "_" are notes for people, not options."""
    v = json.loads((DIR / f"{name}.json").read_text(encoding="utf-8"))
    return {k: x for k, x in v.items() if not k.startswith("_")} if isinstance(v, dict) else v


def line(name: str, /, **values: object) -> str:
    """One short prompt from lines.json, with its placeholders filled."""
    return data("lines")[name].format(**values)


@lru_cache(maxsize=None)
def looks() -> dict[str, Look]:
    """prompts/looks.json, validated (models/film.py)."""
    raw = json.loads((DIR / "looks.json").read_text(encoding="utf-8"))
    return {k: Look.model_validate(drop_notes(v)) for k, v in raw.items() if not k.startswith("_")}


@lru_cache(maxsize=None)
def film() -> FilmOptions:
    """prompts/film.json (narrators, structures, rhythm), validated (models/film.py)."""
    return FilmOptions.model_validate(json.loads((DIR / "film.json").read_text(encoding="utf-8")))
