"""Fast review of rendered scenes, no language model: OCR reads the text on the settled frames (does it fit the
frame, does it overlap, can every word be read?) and CLIP screens the settled frames (placeholder boxes, blank
frames). Node renders the scenes, samples the frames and checks flicker from the pixels; this only judges them.

Measured per scene on this laptop's CPU: ~1 s of OCR (3 frames) and ~0.9 s of CLIP (5 frames, ~180 ms each).
"""

from __future__ import annotations

from ..context.helpers.text import clip
from . import ocr, see
from .helpers.frames import SAFE, cut_words, edge_cuts, overlaps, own_line, same_place, spread, unread, words
from .helpers.images import is_flat, load_image
from .helpers.quality import EMPTY, SIMILAR, SMALL_TEXT, SPARSE, STILL, detail, motion, tallest_text

OCR_FRAMES = 3
CLIP_FRAMES = 5


class SceneReview:
    """One scene's frames, judged: its text (OCR), its pictures (CLIP), how it reads as video (pixels).
    sc: {id, frames: [{t, path}], settled, until, text, holds}. `settled`..`until` is when the scene's layout is
    complete (entrances done, exit not begun); `text` is the text the scene's page draws."""

    def __init__(self, sc: dict):
        self.sc = sc
        self.frames = [(f["t"], load_image(f["path"])) for f in sc["frames"]]
        self.found: list[dict] = []
        self.flagged: list[float] = []
        self.settled = [k for k, (t, _) in enumerate(self.frames) if sc["settled"] <= t <= sc["until"]] or [len(self.frames) // 2]

    def add(self, message: str, t: float | None, severity: str = "warning") -> None:
        self.found.append({"severity": severity, "message": message})
        if t is not None and severity != "info":
            self.flagged.append(t)

    def read_text(self) -> None:
        """OCR on a few settled frames: text off the edge or near it, text over text, cropped or unreadable words."""
        sc, frames = self.sc, self.frames
        self.pick = spread(self.settled, OCR_FRAMES)
        self.every_read = [(frames[k][0], ocr.read(frames[k][1])) for k in self.pick]
        # Text inside the user's screenshots and photos is not the scene's own: the camera may crop it on purpose. The
        # layout rules judge only lines that share most of their words with the text the scene draws.
        own_words = set(words(sc.get("text", "")))
        reads = self.reads = [(t, [l for l in ls if own_line(l, own_words)]) for t, ls in self.every_read]

        cuts = edge_cuts(reads)
        for side, line, t in cuts:
            self.add(f'text runs off the {side} edge at {t:.1f}s: "{clip(line["text"], 40)}"', t)
        for side, line, t in [x for x in edge_cuts(reads, SAFE) if not any(same_place(x[1]["box"], c[1]["box"]) for c in cuts)][:2]:
            self.add(f'text sits within {SAFE:.0%} of the {side} edge at {t:.1f}s: "{clip(line["text"], 40)}"', None, "info")
        pairs = {(a["text"], b["text"]): t for t, lines in reads for a, b in overlaps(lines)}
        for (a, b), t in list(pairs.items())[:2]:
            self.add(f'text overlaps other text at {t:.1f}s: "{clip(a, 30)}" and "{clip(b, 30)}"', t)
        every = [r for _, lines in reads for r in lines]
        want = words(sc.get("text", ""))
        # A word read only in part is cropped (by the frame edge or its box): always a problem, however short the text.
        cut = cut_words(sc.get("text", ""), every)
        for w, frag in cut[:3]:
            at = next((t for t, lines in reads if any(frag in words(r["text"]) for r in lines)), reads[0][0])
            self.add(f'text is cut off at {at:.1f}s: "{w.upper()}" shows only as "{frag.upper()}" (make it smaller or shorter)', at)
        missing = [w for w in unread(sc.get("text", ""), every) if w not in {c[0] for c in cut}]
        if want and missing:
            # Words that animate in or out outside the settled window read as missing too: a few are a hint, most are a problem.
            bad = len(want) >= 3 and len(missing) >= 0.6 * len(want)
            self.add(f"words not readable on screen: {', '.join(missing[:6])}", reads[len(reads) // 2][0] if bad else None, "warning" if bad else "info")
        weak = [r for r in every if r["score"] < 0.7 and len(r["text"]) >= 3]
        if weak:
            self.add(f'some text is hard to read: "{clip(weak[0]["text"], 40)}"', None, "info")

    def screen_pictures(self) -> None:
        """CLIP probes on the settled frames: a blank frame after the scene should have appeared, placeholder boxes."""
        frames = self.frames
        self.looked = sorted(set(spread(self.settled, CLIP_FRAMES)) | set(self.pick))
        self.feats = see.embed_images([frames[k][1] for k in self.looked])
        probes = dict(zip(self.looked, see.probes(self.feats)))
        self.blank = [frames[k][0] for (k, (_, lines)) in zip(self.pick, self.every_read) if not lines and probes[k]["blank"] > 0.5 and is_flat(frames[k][1])]
        if self.blank:
            self.add(f"the frame is blank at {self.blank[0]:.1f}s, after the scene should have appeared", self.blank[0])
        boxes = [frames[k][0] for k in self.looked if probes[k]["placeholder"] > 0.5]
        if len(boxes) >= 2 or (boxes and len(self.looked) < 3):
            self.add(f"looks like empty placeholder boxes at {boxes[0]:.1f}s", boxes[0])

    def measure_video(self) -> dict:
        """How it reads as video (helpers/quality.py): is enough drawn, does anything move, is the text big enough."""
        frames, settled = self.frames, self.settled
        mid = settled[len(settled) // 2]
        d = detail(frames[mid][1])
        if not self.blank and d < EMPTY:
            self.add(f"the frame is nearly empty at {frames[mid][0]:.1f}s: almost nothing is drawn (fill the frame: bigger type, more elements, the user's media)", frames[mid][0])
        elif not self.blank and d < SPARSE:
            self.add(f"the frame is sparse at {frames[mid][0]:.1f}s: most of it is empty background", None, "info")
        held = [frames[k] for k in settled]
        m = motion(held)
        if m is not None and m < STILL and not self.sc.get("holds"):
            span = held[-1][0] - held[0][0]
            self.add(f"almost nothing moves for {span:.1f}s after the scene settles (a camera move, a loop or a reveal keeps it alive)",
                     held[0][0] if span >= 2.5 else None, "warning" if span >= 2.5 else "info")
        lines = [r for _, ls in self.reads for r in ls]
        big = tallest_text(lines)
        if lines and big < SMALL_TEXT:
            self.add(f"the largest text is small for video ({round(big * 1080)} px tall at 1080p): make the main words bigger", self.reads[0][0])
        return {"detail": round(d, 4), "motion": None if m is None else round(m, 2), "text": round(big, 4)}

    def run(self) -> dict:
        """Findings, the first flagged moment (for the vision model) and metrics; `_feat` is the scene's look for the
        film-level comparison (the embedded frame nearest the middle of the settled part)."""
        if not self.frames:
            return {"id": self.sc["id"], "findings": [], "flagged": None}
        self.read_text()
        self.screen_pictures()
        metrics = self.measure_video()
        mid = self.settled[len(self.settled) // 2]
        near = min(range(len(self.looked)), key=lambda i: abs(self.looked[i] - mid))
        return {"id": self.sc["id"], "findings": self.found, "flagged": self.flagged[0] if self.flagged else None, "metrics": metrics, "_feat": self.feats[near]}


class FrameReviewer:
    """Every scene on its own, then the film: a scene whose settled frame looks almost the same as the previous
    scene's (CLIP) is flagged, and every scene carries its similarity to the previous one as a metric."""

    def review(self, scenes: list[dict]) -> list[dict]:
        out = [SceneReview(sc).run() for sc in scenes]
        prev = None
        for r in out:
            f = r.pop("_feat", None)
            if f is not None and prev is not None:
                sim = float(f @ prev)
                r["metrics"]["sim_prev"] = round(sim, 3)
                if sim > SIMILAR:
                    r["findings"].append({"severity": "warning", "message": f"looks almost the same as the previous scene (similarity {sim:.2f}): change the layout, the visual or the background"})
            prev = f if f is not None else prev
        return out
