"""Rules over what OCR read on a scene's rendered frames: text running off the frame, text over text, words that
never became readable. Boxes are (x0, y0, x1, y1) as fractions of the frame."""

from __future__ import annotations

import re

EDGE = 0.006  # a box this close to the border touches it (text that fits keeps a margin)
# Safe margin: on 48 good rendered frames 2 had text within 3% of an edge, against 37/48 frames cropped on purpose.
SAFE = 0.03
SAME_PLACE = 0.03  # how far a box may move between frames and still be the same, unmoving text


def touches_edge(box: tuple, margin: float = EDGE) -> str:
    x0, y0, x1, y1 = box
    for side, hit in (("left", x0 <= margin), ("right", x1 >= 1 - margin), ("top", y0 <= margin), ("bottom", y1 >= 1 - margin)):
        if hit:
            return side
    return ""


def same_place(a: tuple, b: tuple) -> bool:
    return all(abs(p - q) <= SAME_PLACE for p, q in zip(a, b))


def edge_cuts(reads: list[tuple[float, list[dict]]], margin: float = EDGE) -> list[tuple[str, dict, float]]:
    """Text at the frame edge (within `margin`): (side, line, time), once per place (OCR reads a cut word a little
    differently in every frame). Text that crosses the edge while moving (a marquee, a camera push) is fine, so a
    line must be at the edge at the same place in two read frames (or in the only one)."""
    out: list[tuple[str, dict, float]] = []
    for k, (t, lines) in enumerate(reads):
        for r in lines:
            side = touches_edge(r["box"], margin)
            if not side or any(same_place(r["box"], o["box"]) for _, o, _ in out):
                continue
            others = [lines2 for j, (_, lines2) in enumerate(reads) if j != k]
            if not others or any(same_place(r["box"], o["box"]) for lines2 in others for o in lines2):
                out.append((side, r, t))
    return out


def _area(b: tuple) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def overlaps(lines: list[dict], share: float = 0.25) -> list[tuple[dict, dict]]:
    """Pairs of text lines whose boxes cover each other by more than `share` of the smaller one."""
    out = []
    for i, a in enumerate(lines):
        for b in lines[i + 1 :]:
            ix = max(0.0, min(a["box"][2], b["box"][2]) - max(a["box"][0], b["box"][0]))
            iy = max(0.0, min(a["box"][3], b["box"][3]) - max(a["box"][1], b["box"][1]))
            small = min(_area(a["box"]), _area(b["box"]))
            if small > 0 and ix * iy > share * small:
                out.append((a, b))
    return out


def words(text: str) -> list[str]:
    """Distinct words of 3+ letters or digits, lowercased, in order."""
    return list(dict.fromkeys(w for w in re.findall(r"[^\W_]{3,}", (text or "").lower())))


def fragment_of(piece: str, word: str) -> bool:
    """Is `piece` a cropped part of `word`? Either a run inside it ("orbi" of "orbit", "lassica" of "classical"; at
    least 3 letters and 40% of the word, so a short common run like "cal" doesn't count), or a read that keeps a long
    start or end of it and loses the rest: a letter sliced by a box reads as another ("momentui" for "momentum")."""
    if piece == word or len(piece) < 3:
        return False
    if len(piece) >= 0.4 * len(word) and piece in word:
        return True
    if len(piece) > len(word):
        return False
    lead = next((i for i, (x, y) in enumerate(zip(piece, word)) if x != y), min(len(piece), len(word)))
    tail = next((i for i, (x, y) in enumerate(zip(reversed(piece), reversed(word))) if x != y), min(len(piece), len(word)))
    return max(lead, tail) >= max(3, 0.6 * len(word))


def cut_words(expected: str, lines: list[dict]) -> list[tuple[str, str]]:
    """(word, fragment) for each word the scene shows that OCR never read whole, but read part of: text cropped by
    the frame edge (or a box) reads as a fragment of the word."""
    seen = re.sub(r"[\W_]+", "", " ".join(r["text"] for r in lines).lower())
    pieces = [p for r in lines for p in words(r["text"])]
    out = []
    for w in words(expected):
        if w in seen:
            continue
        frag = max((p for p in pieces if fragment_of(p, w)), key=len, default=None)
        if frag:
            out.append((w, frag))
    return out


def unread(expected: str, lines: list[dict]) -> list[str]:
    """Words the scene shows that OCR never read. OCR splits and joins words unpredictably, so a word counts as
    read when it appears anywhere in everything read, spaces removed."""
    seen = re.sub(r"[\W_]+", "", " ".join(r["text"] for r in lines).lower())
    return [w for w in words(expected) if w not in seen]


def spread(ks: list[int], n: int) -> list[int]:
    """At most n of ks, evenly spread (first and last kept)."""
    if len(ks) <= n:
        return ks
    return [ks[round(i * (len(ks) - 1) / (n - 1))] for i in range(n)]


def own_line(line: dict, own_words: set[str]) -> bool:
    """Is this read line the scene's own text? Its words are the scene's words, or cropped parts of them ("ORBI")."""
    ws = words(line["text"])
    mine = lambda w: w in own_words or any(fragment_of(w, o) for o in own_words)  # noqa: E731
    return bool(ws) and bool(own_words) and sum(mine(w) for w in ws) >= 0.5 * len(ws)
