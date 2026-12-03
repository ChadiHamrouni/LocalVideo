"""The icon set: Node draws it, the AI service chooses from it; both files come from one Lucide release."""

import json
from pathlib import Path

from ai.context import icons

NODE_SET = Path(__file__).resolve().parents[2] / "src" / "backend" / "catalog" / "icon-set.json"


def test_node_and_ai_service_know_the_same_icons():
    drawn = json.loads(NODE_SET.read_text(encoding="utf-8"))
    assert drawn["version"] == icons._set()["version"]
    assert set(drawn["icons"]) == set(icons.names())
    assert len(icons.names()) > 1500


def test_subjects_have_icons():
    for name in ("croissant", "wheat", "footprints", "sport-shoe", "droplets", "leaf", "gamepad-2", "mic", "trending-up", "hand-heart"):
        assert name in icons.names()


def test_icon_slots_offer_only_the_nearest_icons(monkeypatch):
    seen = []
    monkeypatch.setattr(icons, "pick", lambda text, k=24, exclude=frozenset(), pool=None: seen.append(text) or ["croissant", "wheat"])
    schema = {"type": "object", "properties": {
        "title": {"type": "string"},
        "features": {"type": "array", "items": {"type": "object", "properties": {"icon": {"type": "string", "enum": icons.names()}, "label": {"type": "string"}}}},
    }}
    icons.narrow_schema(schema, "fresh sourdough every Saturday")
    assert schema["properties"]["features"]["items"]["properties"]["icon"]["enum"] == ["croissant", "wheat"]
    assert seen == ["fresh sourdough every Saturday"]  # one ranking per scene, shared by every icon slot


def test_words_are_stemmed_the_same_on_both_sides():
    assert icons._words("Running shoes for the runners") == icons._words("run shoe runner")
    assert icons._words("baked fresh bakes") == icons._words("bake fresh")
    assert icons._words("berries boxes") == icons._words("berry box")


def test_films_show_things_not_interface_pieces():
    films = icons.film_set()
    for name in ("croissant", "wheat", "sport-shoe", "droplets", "sword", "gamepad-2", "trending-up", "calendar"):
        assert name in films
    for name in ("circle-play", "camera-off", "panel-left", "chevron-down", "align-left", "file-x", "mouse-pointer-click"):
        assert name not in films
