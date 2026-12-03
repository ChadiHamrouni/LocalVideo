from ai.context.colors import theme_from_color
from ai.context.designs import DESIGNS, palette, pick_order


def _luma(h: str) -> float:
    r, g, b = (int(h[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def test_every_preset_reads_well():
    # Text must stand well apart from the page in every preset, light or dark.
    for d in DESIGNS:
        t = palette("#22d3ee", d)
        assert t["mode"] == DESIGNS[d]["mode"]
        assert abs(_luma(t["text"]) - _luma(t["background"])) > 0.6, d


def test_light_presets_are_light_and_dark_ones_dark():
    assert _luma(palette("#e11d48", "swiss")["background"]) > 0.8
    assert _luma(palette("#e11d48", "neon")["background"]) < 0.1


def test_presets_differ_in_accent_scheme():
    # Same main color, different presets: the accent is not just a lighter copy of the main color everywhere.
    accents = {palette("#3b82f6", d)["accent"] for d in DESIGNS}
    assert len(accents) >= 5


def test_recent_presets_are_not_offered():
    offered = pick_order(["neon", "swiss", "luxe"])
    assert "neon" not in offered and "swiss" not in offered and "luxe" in offered


def test_theme_from_color_with_design_keeps_the_preset():
    t = theme_from_color("teal", "editorial")
    assert t["design"] == "editorial" and t["mode"] == "light"
    assert theme_from_color("teal")["text"] == "#f5f7fa"  # no preset: the classic dark theme
