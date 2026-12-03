"""Director rules that live in code: scene count from the length, and library animations shaped as templates."""

from ai.agents.helpers.director import SCENE_MAX_SEC, beat_bounds, library_template


def test_scenes_never_outlast_their_visual():
    for secs in (15, 30, 60, 90):
        lo, hi = beat_bounds(secs)
        assert secs / lo <= SCENE_MAX_SEC and lo < hi


def test_library_item_becomes_a_template():
    item = {
        "name": "headline-slam", "title": "Headline Slam", "description": "A heavy headline slams in.",
        "variables": [
            {"id": "text", "type": "string", "role": "content", "default": "Ship it", "description": "the headline"},
            {"id": "accent_word_index", "type": "number", "role": "content", "default": 1},
            {"id": "speed", "type": "number", "role": "motion", "default": 1},
        ],
    }
    t = library_template(item)
    assert t["id"] == "hf" and t["item"] == "headline-slam"
    assert set(t["schema"]["properties"]) == {"text", "accent_word_index"}  # content only, not motion
    assert t["schema"]["properties"]["text"]["maxLength"] == 16  # short like its default
    assert t["example"]["props"] == {"text": "Ship it", "accent_word_index": 1}


def test_beat_labels_are_described():
    """Beat labels live in prompts/purposes.json (the backend stores any string): each says what a beat does, and the
    closing call to action, which code adds from the user's own words, is one of them."""
    from ai import prompts

    purposes = prompts.data("purposes")
    assert "cta" in purposes and all(isinstance(v, str) and v for v in purposes.values())


def test_web_addresses_are_found_but_code_and_files_are_not():
    from ai.context.helpers.text import urls_in

    assert urls_in("Visit trailmate.app or https://www.Example.io/get.") == {"trailmate.app", "example.io/get"}
    assert urls_in("run main.py, then forecast.json; e.g. 3.5 GB in v1.2") == set()


def test_library_example_never_borrows_another_videos_words():
    item = {"name": "cta-lockup", "title": "CTA Lockup", "description": "A call to action.",
            "variables": [{"id": "action_line", "type": "string", "role": "content", "default": "Start building today"}]}
    ex = library_template(item)["example"]
    assert ex["narration"] == "Start building today." and "LocalReel" not in str(ex)
