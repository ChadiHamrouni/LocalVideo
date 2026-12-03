"""Pixel measures of how a rendered scene reads as a video (not whether it is broken): how much is drawn, how much
moves once it has settled, how large its text is. Calibrated on 180 frames of two real exports (1 fps):
- detail (edge density): frames that were only background scored 0 (29 of 180); one tiny label ~0.003-0.005;
  sparse but real content (a headline, two cards) 0.013-0.03; busy layouts 0.05-0.13.
- motion (mean gray change per second, 0-255): settled scenes over drifting backgrounds 1-5; under 0.8 is a still.
- text: the tallest OCR line as a share of the frame height (1080 p: 0.032 is ~35 px, small for a headline)."""

from __future__ import annotations

EMPTY = 0.006  # detail below this: almost nothing is drawn
SPARSE = 0.012
STILL = 0.8  # gray change per second below this: nothing moves
SMALL_TEXT = 0.032
SIMILAR = 0.84  # CLIP similarity of two consecutive scenes' settled frames above this: they look the same


def detail(im) -> float:
    """Share of pixels on an edge (gradient > 24 at 320x180): text, shapes and pictures make edges, glows do not."""
    import numpy as np

    g = np.asarray(im.convert("L").resize((320, 180)), dtype=np.float32)
    gx = np.abs(np.diff(g, axis=1))[:-1, :]
    gy = np.abs(np.diff(g, axis=0))[:, :-1]
    return float(((gx + gy) > 24).mean())


def motion(frames: list[tuple[float, object]]) -> float | None:
    """Mean gray change per second between consecutive frames (64x36), or None with under ~1 s to compare."""
    import numpy as np

    if len(frames) < 2 or frames[-1][0] - frames[0][0] < 0.9:
        return None
    g = [(t, np.asarray(im.convert("L").resize((64, 36)), dtype=np.float32)) for t, im in frames]
    rates = [float(np.abs(b - a).mean()) / max(1e-3, tb - ta) for (ta, a), (tb, b) in zip(g, g[1:])]
    return sum(rates) / len(rates)


def tallest_text(lines: list[dict]) -> float:
    """Height of the tallest text line OCR read, as a share of the frame height (0 when there is none)."""
    return max((l["box"][3] - l["box"][1] for l in lines), default=0.0)
