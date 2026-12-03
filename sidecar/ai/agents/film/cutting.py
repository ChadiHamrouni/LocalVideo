"""Cutting a film: each shot the model wrote becomes 1-3 quick cuts (coverage), and every cut gets a length in whole
beats, so cuts land on the music's beat and the act that starts on the lift starts where the music lifts."""

from __future__ import annotations

import math

# Camera moves for the extra cuts of one shot (tighter, sideways, handheld: coverage of the same scene).
PUNCH = ["crash-zoom", "truck-left", "dolly-out", "handheld", "truck-right", "dutch", "crane-up"]


def expand_shots(shots: list[dict], n_cuts: int, more_cuts: set[str]) -> list[dict]:
    """Coverage: the model writes each idea once; code cuts photo shots into 1-3 quick cuts (the same scene from
    other angles, tighter or sideways) until the film has about n_cuts cuts. Acts in `more_cuts` (montage acts) take
    the extra cuts first; the opening shot and the end card stay single."""
    body, end = shots[:-1], shots[-1:]
    parts = [1] * len(body)
    can = [i for i, s in enumerate(body) if s["kind"] == "photo" and i > 0]
    pref = [i for i in can if body[i]["act"] in more_cuts] + [i for i in can if body[i]["act"] not in more_cuts]
    extra = n_cuts - len(shots)
    for _ in range(2):  # at most two extra cuts per shot
        for i in pref:
            if extra <= 0:
                break
            parts[i] += 1
            extra -= 1
    out: list[dict] = []
    for g, (s, n) in enumerate(zip(body, parts)):
        for p in range(n):
            c = {**s, "group": g, "part": p, "beats": max(1, round(int(s["beats"]) / n))}
            if p > 0:
                prev = out[-1]["camera"]
                c.update(text="", text_style="none", transition="cut", camera=next(x for x in PUNCH[(g + p) % len(PUNCH) :] + PUNCH if x != prev))
            out.append(c)
    out += [{**s, "group": len(body), "part": 0} for s in end]
    return out


def fit_beats(shots: list[dict], total_beats: int) -> None:
    """Scale shot lengths (whole beats, at least 1) so the film hits the target length exactly."""
    want = [max(1, int(s["beats"])) for s in shots]
    scale = total_beats / max(1, sum(want))
    beats = [max(1, round(w * scale)) for w in want]
    diff = total_beats - sum(beats)
    order = sorted(range(len(beats)), key=lambda i: -beats[i])
    k = 0
    while diff != 0 and k < 1000:
        i = order[k % len(order)]
        if diff > 0:
            beats[i] += 1
            diff -= 1
        elif beats[i] > 1:
            beats[i] -= 1
            diff += 1
        k += 1
    for s, b in zip(shots, beats):
        s["beats"] = b


def lift_beat(energy: list[float], lo: int, hi: int) -> int | None:
    """The beat in [lo, hi] where the music lifts most: the next 4 beats louder than the previous 4."""
    best, best_k = None, None
    for k in range(max(4, lo), min(hi, len(energy) - 4) + 1):
        rise = sum(energy[k : k + 4]) / 4 - sum(energy[k - 4 : k]) / 4
        if best is None or rise > best:
            best, best_k = rise, k
    return best_k


def allocate_beats(shots: list[dict], total: int, beat: float, last_line: str, energy: list[float], from_lift: set[str]) -> int | None:
    """Shot lengths in whole beats. The end card holds the title line plus ~2.5 s of silence-on-screen; when the
    track has a lift (a clear rise in loudness 35-70% in), the first shot of the acts in `from_lift` starts on it.
    Returns that beat."""
    words = len(last_line.split())
    need = max(2, math.ceil(((words / 2.3) + 2.6 if words else 2.8) / beat))
    body = shots[:-1]
    need = max(1, min(need, total - len(body)))
    avail = total - need
    d0 = next((i for i, x in enumerate(body) if x.get("act") in from_lift), None)
    lift = lift_beat(energy, int(avail * 0.35), int(avail * 0.7)) if energy and d0 else None
    if lift is not None and d0 is not None and 0 < d0 < len(body):
        lift = max(d0, min(lift, avail - (len(body) - d0)))
        fit_beats(body[:d0], lift)
        fit_beats(body[d0:], avail - lift)
    else:
        lift = None
        fit_beats(body, avail)
    shots[-1]["beats"] = need
    return lift
