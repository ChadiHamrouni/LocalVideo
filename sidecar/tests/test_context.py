from ai.context.colors import COLOR_PRESETS, color_name, theme_from_color
from ai.context.helpers.text import claimed_numbers, prop_text, word_count


def test_theme_from_named_color():
    t = theme_from_color("orange")
    assert t["primary"] == COLOR_PRESETS["orange"]
    # a dark theme: background and surface are near-black tints of the brand color
    assert t["background"].startswith("#") and t["background"] != t["primary"]


def test_theme_from_hex_and_sentence():
    assert theme_from_color("#ff8800")["primary"] == "#ff8800"
    assert theme_from_color("ff8800")["primary"] == "#ff8800"
    assert theme_from_color("make it emerald please")["primary"] == COLOR_PRESETS["emerald"]


def test_theme_from_unknown_color():
    assert theme_from_color("chartreuse-ish") is None


def test_color_name_roundtrip():
    assert color_name(COLOR_PRESETS["cyan"]) == "cyan"
    assert color_name("#123456") == "#123456"


def test_claimed_numbers_digits_and_words():
    assert claimed_numbers("Speaks five languages, 100M params, 1080p on 8 GB, one click") == [5.0, 8.0, 100.0, 1080.0]


def test_prop_text_skips_code_icons_and_assets():
    props = {"title": "Fast", "icon": "cpu", "asset": "asset_x1", "code": "x = 1", "items": [{"label": "A"}]}
    assert prop_text(props).split() == ["Fast", "A"]


def test_word_count():
    assert word_count("  Silence before   the roar. ") == 4


def test_text_problems_catch_broken_visible_text():
    from ai.context.helpers.text import text_problems

    # Seen in real exports: emphasis markup shown literally, a word-swap line cut mid-sentence with a repeated word.
    assert len(text_problems({"text": "took [768 seconds] before", "emphasis": "[415 seconds]"}, "make a video")) == 2
    errs = text_problems({"prefix": "Six", "options": "of,six,lines", "suffix": "are audible in a"}, "x")
    assert any("mid-sentence" in e for e in errs) and any("repeats" in e for e in errs)
    # Not problems: a prefix that leads into rotating words, a finished line, brackets the user wrote themselves.
    assert text_problems({"prefix": "Built for", "options": "teams,makers"}, "x") == []
    assert text_problems({"headline": "Your dinner, ready in ten minutes."}, "x") == []
    assert text_problems({"text": "Press [Enter] to start"}, "the key [Enter]") == []
