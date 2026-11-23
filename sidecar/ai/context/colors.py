"""Color themes from one brand color (used by the agent's set_colors tool and the film director)."""

from __future__ import annotations

import re

COLOR_PRESETS = {
    "cyan": "#22d3ee", "teal": "#2dd4bf", "sky": "#38bdf8", "blue": "#3b82f6", "indigo": "#6366f1", "purple": "#a855f7",
    "pink": "#ec4899", "rose": "#f43f5e", "red": "#ef4444", "orange": "#f97316", "amber": "#f59e0b", "yellow": "#eab308",
    "lime": "#84cc16", "green": "#22c55e", "emerald": "#10b981", "white": "#e5e7eb", "gold": "#d4a24c", "mint": "#5eead4",
}


def _mix(a: str, b: str, t: float) -> str:
    x = [int(a[i : i + 2], 16) for i in (1, 3, 5)]
    y = [int(b[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(u + (v - u) * t):02x}" for u, v in zip(x, y))


def theme_from_color(value: str) -> dict | None:
    """A full, legible dark theme from one brand color: tinted near-black surfaces, light accent, soft muted text."""
    v = value.strip().lower()
    hexv = COLOR_PRESETS.get(v)
    if not hexv:
        m = re.fullmatch(r"#?([0-9a-f]{6})", v) or re.search(r"#([0-9a-f]{6})\b", v)
        hexv = f"#{m.group(1)}" if m else next((h for name, h in COLOR_PRESETS.items() if re.search(rf"\b{name}\b", v)), None)
    if not hexv:
        return None
    return {
        "primary": hexv,
        "accent": _mix(hexv, "#ffffff", 0.55),
        "background": _mix(hexv, "#000000", 0.95),
        "surface": _mix(hexv, "#000000", 0.86),
        "muted": _mix(hexv, "#e5e7eb", 0.78),
        "text": "#f5f7fa",
    }


def color_name(hexv: str) -> str:
    return next((n for n, h in COLOR_PRESETS.items() if h.lower() == hexv.lower()), hexv)
