"""The text gates around footage: titles rejected before download, unsafe descriptions after viewing."""

import pytest

from ai.media.footage import BAD_TITLES, UNSAFE_WORDS


@pytest.mark.parametrize(
    "title",
    [
        "Pop Smoke - Ferrari feat. Central Cee (Official Video)",
        "Picking Up UBER Riders In A Ferrari!",
        "Ferrari 296 GTB REVIEW",
        "I BOUGHT a Ferrari at 22",
        "Ferrari 812 POV test drive",
    ],
)
def test_bad_titles_are_dropped(title):
    assert BAD_TITLES.search(title)


@pytest.mark.parametrize("title", ["Ferrari 812 GTS -- Dolomites (4K) cinematic", "Ferrari B Roll Cinematic | Sony A7SIII 4K", "GT3 458 [4K]"])
def test_film_footage_titles_pass(title):
    assert not BAD_TITLES.search(title)


@pytest.mark.parametrize(
    "desc,unsafe",
    [
        ("A group of armed individuals in tactical gear are standing", True),
        ("Masked men holding rifles near a container", True),
        ("A red Ferrari 812 on a mountain road at sunset", False),
        ("A Ferrari with a fireplace-red paint", False),
    ],
)
def test_unsafe_words(desc, unsafe):
    assert bool(UNSAFE_WORDS.search(desc)) is unsafe


# ---- trimming chosen moments to one continuous shot, and the hero car color

import numpy as np  # noqa: E402

from ai.media.footage import Window, _align, _cuts, hero_color  # noqa: E402


def _clip(*shots):
    """Synthetic 64x36 gray frames: each shot its own smooth picture, panning a little every frame (camera motion)."""
    X, Y = np.meshgrid(np.arange(64), np.arange(36))
    out = []
    for s, (n, level) in enumerate(shots):
        out += [(level + 50 * np.sin((X + k * 0.6) / 4 + s * 1.7) * np.cos(Y / 5 + s)).ravel().astype(np.float32) for k in range(n)]
    return np.stack(out)


def test_cuts_found_at_shot_boundaries_not_inside_moves():
    G = _clip((30, 40), (25, 160), (20, 90))
    assert _cuts(G) == [30, 55]


def test_align_finds_the_scored_moment_in_another_encode():
    G = _clip((40, 40), (40, 160))
    R = G[47:67] * 0.97 + 3  # the scored window, as a slightly different encode
    i, cost = _align(G, R)
    assert i == 47 and cost < 14


def test_hero_color_named_or_most_footage():
    def w(c, s=1.0):
        return Window("x", 0, s, None, colors={k: (0.95 if k == c else 0.01) for k in ("red", "black", "yellow")})

    ws = [w("black"), w("black"), w("red"), w("yellow")]
    assert hero_color(ws, "a launch film") == "black"
    assert hero_color(ws, "make it about the red one") == "red"
