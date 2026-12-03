"""Design presets: whole visual systems a video is built in (typeface pairing, light or dark, palette scheme,
background system, how things enter). Each has a description a model can choose from; the rendering side of
each preset (fonts, backgrounds, entrances) lives in src/backend/render/design.ts under the same id.

The palette is computed from the video's main color by the preset's scheme, so two videos about the same kind
of subject still differ when their presets differ, and a preset is not repeated in consecutive videos."""

from __future__ import annotations

import colorsys

DESIGNS: dict[str, dict] = {
    "swiss": {"style": "light and crisp: big tight grotesk headlines, black ink on warm white, one strong color, grid lines", "mode": "light", "scheme": "mono"},
    "neon": {"style": "dark night with vivid neon: wide futuristic display type, two glowing hues in an aurora", "mode": "dark", "scheme": "triad"},
    "editorial": {"style": "light magazine: elegant serif headlines on cream paper, refined, calm and literary", "mode": "light", "scheme": "analogous"},
    "brutal": {"style": "loud brutalist: heavy black type, thick outlines, flat bright color blocks, hard shadows", "mode": "light", "scheme": "complement"},
    "luxe": {"style": "dark and premium: serif display, warm gold accents, a spotlight on deep black", "mode": "dark", "scheme": "gold"},
    "pop": {"style": "bright and playful: rounded bold type, candy gradient colors on a light background", "mode": "light", "scheme": "triad"},
    "terminal": {"style": "developer tech: monospace headlines, fine grid, code-editor feel on near-black", "mode": "dark", "scheme": "complement"},
    "studio": {"style": "minimal dark studio: geometric sans, flat charcoal, one sharp accent and lots of space", "mode": "dark", "scheme": "mono"},
}


def _hls(hexv: str) -> tuple[float, float, float]:
    r, g, b = (int(hexv[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return colorsys.rgb_to_hls(r, g, b)


def _hex(h: float, l: float, s: float) -> str:
    r, g, b = colorsys.hls_to_rgb(h % 1.0, max(0.0, min(1.0, l)), max(0.0, min(1.0, s)))
    return "#" + "".join(f"{round(x * 255):02x}" for x in (r, g, b))


def palette(primary: str, design: str) -> dict:
    """A full theme for a preset from one main color: background, surface, text, muted, primary, accent, glow, mode."""
    d = DESIGNS.get(design) or DESIGNS["studio"]
    h, l, s = _hls(primary)
    s = max(s, 0.55)
    accent_h = {"complement": h + 0.5, "triad": h + 1 / 3, "analogous": h + 0.09, "mono": h, "gold": 0.11}[d["scheme"]]
    if d["mode"] == "light":
        p = _hex(h, min(l, 0.47), s)  # dark enough to read on a light page
        a = _hex(accent_h, 0.52 if d["scheme"] != "mono" else 0.3, s if d["scheme"] != "gold" else 0.6)
        # The page is the largest area: tinted, never saturated (bright color belongs in small areas, the 60-30-10 rule).
        # Brutal's flat page in the accent hue was 0.85 saturated (pink, cyan, lilac walls behind every word).
        bg = _hex(h, 0.955, 0.35) if design != "brutal" else _hex(accent_h, 0.9, 0.42)
        return {"mode": "light", "primary": p, "accent": a, "background": bg, "surface": "#ffffff", "text": _hex(h, 0.09, 0.25),
                "muted": _hex(h, 0.36, 0.12), "glow": 0.28}
    p = _hex(h, max(0.55, min(l, 0.64)), s)
    a = _hex(accent_h, 0.68 if d["scheme"] != "mono" else 0.82, s if d["scheme"] != "gold" else 0.62)
    bg = {"luxe": _hex(0.08, 0.035, 0.25), "studio": _hex(h, 0.085, 0.06), "terminal": _hex(h, 0.045, 0.2)}.get(design, _hex(h, 0.05, 0.45))
    return {"mode": "dark", "primary": p, "accent": a, "background": bg, "surface": _hex(h, 0.11, 0.25), "text": "#f5f7fa",
            "muted": _hex(h, 0.74, 0.12), "glow": 0.5 if design in ("neon",) else 0.38 if design != "studio" else 0.18}


def pick_order(recent: list[str]) -> list[str]:
    """Presets a new video may use: every preset except those of the last two videos (unless nothing is left)."""
    avoid = set(recent[:2])
    return [k for k in DESIGNS if k not in avoid] or list(DESIGNS)
