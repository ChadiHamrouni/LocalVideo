"""The frame-review rules (no models): text off the frame edge, text over text, words never read; and how film
shots are spread over the user's own media."""

from ai.media.matching import assign_media
from ai.media.helpers.frames import cut_words, edge_cuts, fragment_of, overlaps, touches_edge, unread, words


def line(text, box, score=0.99):
    return {"text": text, "box": box, "score": score}


def test_touches_edge_names_the_side():
    assert touches_edge((0.0, 0.4, 0.5, 0.5)) == "left"
    assert touches_edge((0.5, 0.4, 1.0, 0.5)) == "right"
    assert touches_edge((0.1, 0.1, 0.9, 0.9)) == ""


def test_text_cut_by_the_edge_must_stay_put():
    cut = line("LOCALF", (0.6, 0.4, 1.0, 0.55))
    assert [s for s, _, _ in edge_cuts([(1.5, [cut]), (2.0, [cut])])] == ["right"]
    # A marquee crossing the edge moves between frames: not cut.
    moving = [(1.5, [line("SPEED", (0.7, 0.4, 1.0, 0.5))]), (2.0, [line("SPEED", (0.4, 0.4, 1.0, 0.5))])]
    assert edge_cuts(moving) == []
    # Only one frame read: one hit is enough.
    assert len(edge_cuts([(1.5, [cut])])) == 1
    # Text with a margin is fine.
    assert edge_cuts([(1.5, [line("Fits", (0.2, 0.4, 0.8, 0.5))])]) == []
    # OCR reads a cut word differently in each frame: still one finding.
    again = line("LOCALR", (0.6, 0.4, 1.0, 0.55))
    assert len(edge_cuts([(1.5, [cut]), (2.0, [again]), (2.5, [cut])])) == 1
    # Within the safe margin but not touching: found only with the wider margin.
    near = line("Close", (0.3, 0.4, 0.98, 0.5))
    assert edge_cuts([(1.5, [near])]) == [] and len(edge_cuts([(1.5, [near])], 0.03)) == 1


def test_overlapping_lines():
    a, b = line("Built for speed", (0.2, 0.40, 0.8, 0.50)), line("Made to last", (0.25, 0.43, 0.75, 0.53))
    assert overlaps([a, b]) == [(a, b)]
    assert overlaps([a, line("Below", (0.2, 0.6, 0.8, 0.7))]) == []


def test_unread_words_survive_ocr_spacing():
    read = [line("Every order ships within", (0, 0, 1, 1)), line("twodays", (0, 0, 1, 1))]
    assert unread("Every order ships within two days, guaranteed", read) == ["guaranteed"]
    assert words("A to Z: the 1080p way") == ["the", "1080p", "way"]


def test_media_spread_over_the_users_photos():
    items = [{"asset": "a"}, {"asset": "b"}]
    # "a" fits both shots slightly better; the reuse penalty gives the second shot to "b".
    sims = [[0.30, 0.30], [0.29, 0.295]]
    assert assign_media(["x", "y"], ["x", "y"], items, sims) == [0, 1]
    # A far better match is reused rather than swapped for a poor one.
    sims = [[0.30, 0.30], [0.10, 0.10]]
    assert assign_media(["x", "y"], ["x", "y"], items, sims) == [0, 0]
    assert assign_media(["x"], ["x"], [], []) == [None]


def test_quality_measures():
    from PIL import Image, ImageDraw

    from ai.media.helpers.quality import EMPTY, SMALL_TEXT, STILL, detail, motion, tallest_text

    flat = Image.new("RGB", (640, 360), (8, 12, 20))
    busy = flat.copy()
    d = ImageDraw.Draw(busy)
    for i in range(12):
        d.rectangle([20 + i * 50, 60, 50 + i * 50, 300], outline=(240, 240, 240), width=3)
    assert detail(flat) < EMPTY < detail(busy)
    # A still frame held for 2 s does not move; a frame whose content shifts does.
    assert motion([(0.0, busy), (1.0, busy), (2.0, busy)]) < STILL
    shifted = Image.new("RGB", (640, 360), (8, 12, 20))
    ImageDraw.Draw(shifted).rectangle([300, 0, 640, 360], fill=(200, 200, 200))
    assert motion([(0.0, flat), (1.0, shifted)]) > STILL
    assert motion([(0.0, flat), (0.5, flat)]) is None  # too short to judge
    assert tallest_text([{"box": (0.1, 0.1, 0.5, 0.12)}]) < SMALL_TEXT < tallest_text([{"box": (0.1, 0.1, 0.5, 0.2)}])


def test_cropped_words_read_as_fragments():
    # What OCR read on a real export whose display text ran off the frame (and out of its line box).
    assert fragment_of("orbi", "orbit") and fragment_of("lassica", "classical") and fragment_of("momentui", "momentum")
    # A short common run, the whole word, or a different word are not crops.
    assert not fragment_of("cal", "classical") and not fragment_of("orbit", "orbit") and not fragment_of("gravity", "orbit")
    read = [line("ORBI", (0, 0.4, 0.5, 0.6)), line("LOCKS", (0.2, 0.4, 0.8, 0.6))]
    assert cut_words("ORBIT LOCKS", read) == [("orbit", "orbi")]
    assert cut_words("GRAVITY PULLS", [line("GRAVITY PULLS", (0.2, 0.4, 0.8, 0.6))]) == []
