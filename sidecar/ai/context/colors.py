"""Color themes from one brand color (used by the agent's set_colors tool and the film director)."""

from __future__ import annotations

import re

from .helpers.color import mix

COLOR_PRESETS = {
    "cyan": "#22d3ee", "teal": "#2dd4bf", "sky": "#38bdf8", "blue": "#3b82f6", "indigo": "#6366f1", "purple": "#a855f7",
    "pink": "#ec4899", "rose": "#f43f5e", "red": "#ef4444", "orange": "#f97316", "amber": "#f59e0b", "yellow": "#eab308",
    "lime": "#84cc16", "green": "#22c55e", "emerald": "#10b981", "white": "#e5e7eb", "gold": "#d4a24c", "mint": "#5eead4",
}


# What each color suggests, so a model can match a subject to a color instead of defaulting to blue.
COLOR_MOODS = {
    "red": "passion, urgency, speed, sport", "orange": "energy, warmth, fun, food, sunsets", "amber": "warm light, autumn, honey, coffee",
    "yellow": "joy, sunshine, optimism, kids", "lime": "fresh, zesty, playful", "green": "nature, growth, health, money",
    "emerald": "luxury, plants, calm nature", "teal": "calm, wellness, the sea", "mint": "fresh, clean, gentle",
    "cyan": "tech, digital, futuristic", "sky": "open air, travel, daylight", "blue": "trust, finance, corporate",
    "indigo": "night, depth, focus, science", "purple": "creativity, magic, music", "pink": "playful, beauty, candy",
    "rose": "romance, fashion, flowers", "gold": "premium, craft, heritage, awards",
}


def theme_from_color(value: str, design: str | None = None) -> dict | None:
    """A full, legible theme from one brand color. With a design preset (context/designs.py) the palette follows
    the preset (light or dark, complementary/triadic/... accent); without, a dark theme in the color's own hue."""
    if design:
        base = theme_from_color(value)
        if not base:
            return None
        from .designs import palette

        return {**palette(base["primary"], design), "design": design}
    v = value.strip().lower()
    hexv = COLOR_PRESETS.get(v)
    if not hexv:
        m = re.fullmatch(r"#?([0-9a-f]{6})", v) or re.search(r"#([0-9a-f]{6})\b", v)
        hexv = f"#{m.group(1)}" if m else next((h for name, h in COLOR_PRESETS.items() if re.search(rf"\b{name}\b", v)), None)
    if not hexv:
        return None
    return {
        "primary": hexv,
        "accent": mix(hexv, "#ffffff", 0.55),
        "background": mix(hexv, "#000000", 0.95),
        "surface": mix(hexv, "#000000", 0.86),
        "muted": mix(hexv, "#e5e7eb", 0.78),
        "text": "#f5f7fa",
    }


def color_name(hexv: str) -> str:
    return next((n for n, h in COLOR_PRESETS.items() if h.lower() == hexv.lower()), hexv)
