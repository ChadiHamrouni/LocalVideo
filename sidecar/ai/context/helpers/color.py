"""Color math."""

from __future__ import annotations


def mix(a: str, b: str, t: float) -> str:
    """Blend two #rrggbb colors: t=0 gives a, t=1 gives b."""
    x = [int(a[i : i + 2], 16) for i in (1, 3, 5)]
    y = [int(b[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(u + (v - u) * t):02x}" for u, v in zip(x, y))
