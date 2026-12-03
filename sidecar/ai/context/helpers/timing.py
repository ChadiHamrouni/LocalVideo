"""How long a project actually plays."""

from __future__ import annotations

from .. import vocab
from ...models.project import Project


def runtime(p: Project, s: dict) -> float:
    """What actually plays: shot durations minus the overlap of each transition."""
    r = s["render"]
    base = float(r.get("transitionSec", 0.6)) if r.get("transition", "fade") != "none" else 0.0
    total = sum(x["duration"] for x in p["scenes"])
    trans = vocab.transitions()  # None = the Settings dissolve length
    for x in p["scenes"][1:]:
        t = trans.get(x.get("transition", "blur"), None)
        total -= (t if t is not None else base) if base > 0 else 0
    return max(0.0, total)
