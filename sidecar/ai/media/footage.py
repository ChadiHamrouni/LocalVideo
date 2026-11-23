"""Footage sourcing for films: find, download and *watch* clips, then hand each shot its best moment.

1. Search like an editor pulling b-roll: "{subject} official film / cinematic 4k / commercial / b-roll",
   dropping vlogs, reviews, pranks, tutorials and music videos by title.
2. Rank candidate videos by their thumbnails with the CLIP probes (fast), keep the best few.
3. Download a section of each (whole short videos, 45 s of long ones) at low resolution, DOWNLOADS at a
   time; each is scored as soon as it lands while the next ones download.
4. Score every second of footage (relevance, people, amateur look, text, unsafe, graphics), find the
   source's own cuts from jumps between frame embeddings, keep the best clean ~2 s windows.
5. Match windows to shots by each shot's description (no window used twice, sources alternated).
   Shots in the drive act prefer moving footage; every shot prefers the film's hero-car color.
6. Final gate on the chosen windows only (vision LLM, LLM_PARALLEL at a time): no unsafe content, no
   readable plates or overlays; rejected moments are replaced from the remaining windows.
7. Re-download each chosen moment at FINAL_HEIGHT, line it up frame-exactly with the scored low-res
   frames, and import only the continuous shot around it (the source's own cuts are trimmed off).
"""

from __future__ import annotations

import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from ..core import node

from ..media import see, video, vision, web
from ..core.jobs import check_cancel, log, progress

# Resource limits: network-bound downloads overlap; CLIP scoring serializes itself (see.py lock);
# the GPU model gets at most two concurrent requests.
DOWNLOADS = 3
LLM_PARALLEL = 2

STYLE_QUERIES = ["{s} official film", "{s} cinematic 4k", "{s} commercial", "{s} b-roll", "{s} cinematic film"]
BAD_TITLES = re.compile(
    r"\b(review|vlog|prank|reaction|reacts?|unboxing|tutorial|how to|i bought|buying|walk ?around|podcast|interview|uber|"
    r"challenge|price|cost|vs|versus|compilation|fails?|asmr|detailing|repair|install(ing|ation)?|test drive|pov|"
    r"news|explained|top \d+|ranking|feat\.?|ft\.|official (music )?video|lyrics?|remix|music video|mukbang|shorts?)\b",
    re.I,
)
UNSAFE_WORDS = re.compile(
    r"\b(weapon|weapons|gun|guns|rifle|pistol|firearm|armed|shoot\w*|mask(ed|s)?|balaclava|tactical|soldier|militar\w*|police|"
    r"blood\w*|injur\w*|fight\w*|violen\w*|knife|explosi\w*|grenade|riot|crash(ed|es)?|wreck\w*|corpse|dead)\b",
    re.I,
)
STEP = 1.0  # seconds between scored frames
WIN = 2  # frames per window (~2 s)
SEGMENT = 7.0  # most seconds imported after a chosen moment
FINAL_HEIGHT = 720  # chosen moments are re-downloaded at this height (scoring happens on cheap low-res copies)
ALIGN_MAX = 14.0  # mean abs difference (0-255, mean-removed 64x36 gray) above which the re-download didn't line up
HERO_THEME = {"red": "red", "yellow": "yellow", "orange": "orange", "blue": "blue", "green": "green", "black": "white", "white": "white", "silver": "white"}


@dataclass
class Window:
    src: str  # temp file of the downloaded section
    start: float  # seconds into src
    score: float
    emb: object  # mean CLIP embedding of the window
    video: dict = field(default_factory=dict)  # provenance: title, credit, source, license
    seen: str = ""
    used: bool = False
    asset: str = ""  # set by import_chosen
    offset: float = 0.0  # where the moment starts inside the imported clip
    clean: float = 0.0  # seconds of the imported clip (one continuous shot)
    vid: dict = field(default_factory=dict)  # the search result (url) for re-downloading
    sec_start: float = 0.0  # where the low-res section started in the source video
    moving: float = 0.0  # 0 parked/static .. 1 driving at speed
    colors: dict = field(default_factory=dict)  # car color probabilities
    plate: float = 0.0


def _candidates(subject: str, extra: list[str]) -> list[dict]:
    qs = [q.format(s=subject) for q in STYLE_QUERIES] + extra
    seen: dict[str, dict] = {}

    def one(q: str) -> list[dict]:
        try:
            return video.search(q, 8, max_minutes=20)
        except Exception as e:
            log(f"video search '{q}' failed: {e}", "warn", topic="film")
            return []

    with ThreadPoolExecutor(4) as ex:  # searches are network-bound
        for rows in ex.map(one, qs):
            for c in rows:
                if c["id"] not in seen and not BAD_TITLES.search(c["title"]):
                    seen[c["id"]] = c
    return list(seen.values())


def _rank_by_thumbnail(cands: list[dict], subject: str, keep: int) -> list[dict]:
    """CLIP-rank thumbnails: on-subject, professional, no people/unsafe. Thumbnails have text, so text isn't gated."""
    def fetch(c):
        try:
            return c, see.from_b64(web.thumbnail_b64(c["thumb"]))
        except Exception:
            return c, None

    with ThreadPoolExecutor(8) as ex:
        got = [(c, im) for c, im in ex.map(fetch, cands) if im is not None]
    if not got:
        return []
    js = see.judge(see.embed_images([im for _, im in got]), subject)
    ranked = sorted(
        ((see.quality(j) - 1.5 * j["people"] - 2 * j["unsafe"], c, j) for (c, _), j in zip(got, js) if j["unsafe"] < 0.5 and j["relevance"] > 0.5),
        key=lambda x: -x[0],
    )
    for s, c, j in ranked[:keep]:
        log(f"footage candidate {s:.2f}: {c['title'][:60]}", topic="film")
    return [c for _, c, _ in ranked[:keep]]


def _windows_from(path: str, subject: str, meta: dict, people_ok: bool, vid: dict | None = None, sec_start: float = 0.0) -> list[Window]:
    import numpy as np

    frames = video.frames_every(path, STEP, 320)
    if len(frames) < WIN:
        return []
    feats = see.embed_images([im for _, im in frames])
    js = see.judge(feats, subject)
    cols = see.colors(feats)
    gray = [np.asarray(im.convert("L").resize((64, 36)), dtype=np.float32) for _, im in frames]
    # Source cuts: a big jump between consecutive frame embeddings starts a new segment.
    seg = [0]
    for i in range(1, len(frames)):
        seg.append(seg[-1] + (1 if float(feats[i] @ feats[i - 1]) < 0.82 else 0))
    out: list[Window] = []
    i = 0
    while i + WIN <= len(frames):
        idx = list(range(i, i + WIN))
        if len({seg[k] for k in idx}) == 1 and all(see.usable(js[k], people_ok) for k in idx):
            emb = feats[idx].mean(dim=0)
            emb = emb / emb.norm()
            score = sum(see.quality(js[k]) for k in idx) / WIN
            # Movement: the "driving" probe plus how much the picture actually changes within the shot
            # (the probe alone calls a car parked on a road "driving").
            pix = float(np.abs(gray[idx[-1]] - gray[idx[0]]).mean())
            moving = 0.5 * sum(js[k]["moving"] for k in idx) / WIN + 0.5 * min(1.0, pix / 30.0)
            color = {c: sum(cols[k][c] for k in idx) / WIN for c in cols[i]}
            out.append(Window(
                path, max(0.0, frames[i][0] - STEP / 2), score, emb, meta, vid=vid or {}, sec_start=sec_start,
                moving=moving, colors=color, plate=sum(js[k]["plate"] for k in idx) / WIN,
            ))
            i += WIN  # non-overlapping
        else:
            i += 1
    return out


def gather(subject: str, wants: list[str], max_videos: int, max_height: int, people_ok: bool = False) -> tuple[list[Window], list[str]]:
    """Find, download and score footage. Returns usable windows (pointing at temp files) and the temp
    folders to clean up once the chosen windows have been imported."""
    progress("Footage: searching", 0.08)
    see.warm()
    extra = [f"{subject} {w.split()[-1]} cinematic" for w in wants[:3] if w.strip()]
    cands = _candidates(subject, extra)
    log(f"footage: {len(cands)} candidate videos after title filters", topic="film")
    picked = _rank_by_thumbnail(cands, subject, max_videos)
    temps: list[str] = []
    done = 0

    def fetch_and_score(c: dict) -> list[Window]:
        nonlocal done
        check_cancel()
        sec = None
        try:
            dur = float(c.get("duration") or 60)
            start, length = (0.0, min(dur, 75.0)) if dur <= 150 else (dur * 0.15, 45.0)
            sec = video.download_section(c, start, length, max_height)
            temps.append(sec["dir"])
            meta = {"title": c["title"], "credit": sec["credit"], "source": sec["source"], "license": sec["license"]}
            ws = _windows_from(sec["path"], subject, meta, people_ok, vid=c, sec_start=start)
            log(f"footage: {len(ws)} usable moments in {c['title'][:50]}", topic="film")
            return ws
        except Exception as e:
            log(f"footage download failed ({c['id']}): {e}", "warn", topic="film")
            return []
        finally:
            done += 1
            progress(f"Footage: watched {done}/{len(picked)} videos", 0.1 + 0.45 * done / max(1, len(picked)))

    windows: list[Window] = []
    with ThreadPoolExecutor(DOWNLOADS) as ex:
        for ws in ex.map(fetch_and_score, picked):
            windows += ws
    return windows, temps


def hero_color(windows: list[Window], request: str = "") -> str:
    """The film's one car color: the one the request names, else the color with the most (and best) footage."""
    m = re.search(r"\b(red|black|white|silver|gr[ae]y|yellow|blue|orange|green)\b", request, re.I)
    if m:
        c = m.group(1).lower()
        return "silver" if c in ("grey", "gray") else c
    tally: dict[str, float] = {}
    for w in windows:
        if not w.colors:
            continue
        c, p = max(w.colors.items(), key=lambda kv: kv[1])
        if p > 0.8:
            tally[c] = tally.get(c, 0.0) + w.score
    return max(tally, key=lambda c: tally[c]) if tally else ""


def match(windows: list[Window], wants: list[str], subject: str, acts: list[str] | None = None, groups: list[int] | None = None, hero: str = "") -> list[Window | None]:
    """Best unused window for each shot description.

    - Cuts of one planned shot (same group) prefer the same source: coverage of one scene from several angles.
      Otherwise sources alternate so consecutive cuts don't come from one clip.
    - Drive-act shots prefer moving footage; every shot prefers the hero car color and avoids readable plates.
    """
    if not windows:
        return [None] * len(wants)
    torch = see._load()["torch"]
    E = torch.stack([w.emb for w in windows])
    acts = acts or [""] * len(wants)
    groups = groups if groups is not None else list(range(len(wants)))
    out: list[Window | None] = []
    last_src = None
    group_src: dict[int, str] = {}
    for k, want in enumerate(wants):
        t = see._text(f"{subject}, {want}" if want else subject)
        sims = (E @ t).tolist()
        g = groups[k]
        best, best_s = None, -9.0
        for w, s in zip(windows, sims):
            if w.used:
                continue
            sc = 3 * s + 0.4 * w.score - 0.8 * w.plate
            if g in group_src:
                sc += 0.6 if w.src == group_src[g] else 0.0
            elif w.src == last_src:
                sc -= 0.35
            sc += {"drive": 1.5, "hero": 0.6}.get(acts[k], 0.0) * w.moving
            if hero and w.colors:
                sc += 1.2 * w.colors.get(hero, 0.0) - 0.8 * max((p for c, p in w.colors.items() if c != hero), default=0.0)
            if sc > best_s:
                best, best_s = w, sc
        if best is None:  # all used: allow reuse of the best one
            best = windows[max(range(len(windows)), key=lambda i: sims[i])]
        best.used = True
        last_src = best.src
        group_src.setdefault(g, best.src)
        out.append(best)
    return out


def final_check(chosen: list[Window | None], subject: str) -> list[Window | None]:
    """The vision LLM looks at the middle frame of each distinct chosen window: unsafe content, readable
    plates/company names and overlays reject it (plus an unsafe-word backstop on its description)."""
    uniq = list({(w.src, w.start): w for w in chosen if w}.values())

    def check(w: Window) -> tuple[tuple, bool]:
        check_cancel()
        try:
            (_, b64), = video.frames(w.src, [w.start + 1.0])
            f = vision.judge_frame(b64, subject)
            w.seen = f["shows"]
            ok = not (f["unsafe"] or f.get("plate_text") or f.get("text_overlay") or UNSAFE_WORDS.search(f["shows"]))
        except Exception as e:
            log(f"final check skipped ({w.start:.0f}s of {w.video.get('title', '')[:30]}): {e}", "warn", topic="film")
            ok = True
        if not ok:
            log(f"final check rejected a moment: {w.seen[:80]}", "warn", topic="film")
        return (w.src, w.start), ok

    progress(f"Footage: final check of {len(uniq)} moments", 0.58)
    with ThreadPoolExecutor(LLM_PARALLEL) as ex:
        verdict = dict(ex.map(check, uniq))
    return [w if w and verdict.get((w.src, w.start), True) else None for w in chosen]


def choose(windows: list[Window], wants: list[str], subject: str, acts: list[str], groups: list[int], hero: str, rounds: int = 2) -> list[Window | None]:
    """match + final_check; shots whose moment was rejected get the next best remaining one (checked again)."""
    chosen = final_check(match(windows, wants, subject, acts, groups, hero), subject)
    for _ in range(rounds - 1):
        holes = [k for k, w in enumerate(chosen) if w is None]
        if not holes or all(w.used for w in windows):
            break
        again = final_check(match(windows, [wants[k] for k in holes], subject, [acts[k] for k in holes], [groups[k] for k in holes], hero), subject)
        for k, w in zip(holes, again):
            chosen[k] = w
    return chosen


def _cuts(G) -> list[int]:
    """Frame indices where the source's own edit cuts to a new shot: a jump far above the local frame-to-frame change
    (a fast pan changes every frame a lot, so it raises the local norm and isn't mistaken for a cut)."""
    import numpy as np

    if len(G) < 3:
        return []
    d = np.abs(np.diff(G, axis=0)).mean(axis=1)
    out = []
    for i in range(len(d)):
        lo, hi = max(0, i - 5), min(len(d), i + 6)
        rest = np.delete(d[lo:hi], i - lo)
        if d[i] > max(14.0, 3.5 * float(np.median(rest)) if len(rest) else 0.0):
            out.append(i + 1)
    return out


def _align(H, R) -> tuple[int, float]:
    """Index in H (10 fps) where R's first frame is: three reference frames 0.5 s apart, mean-removed (robust to
    the different encodes), matched by mean absolute difference."""
    import numpy as np

    if len(R) < 16 or len(H) < 12:
        return -1, 1e9
    norm = lambda X: X - X.mean(axis=-1, keepdims=True)  # noqa: E731
    Hn = norm(H)
    m = len(H) - 10
    cost = sum(np.abs(Hn[k : k + m] - norm(R[5 + k])).mean(axis=1) for k in (0, 5, 10)) / 3
    i = int(np.argmin(cost))
    return i - 5, float(cost[i])  # R[5] sits at H[i], so R[0] at i - 5


def _prepare(w: Window, height: int) -> dict:
    """Where the imported clip comes from: the chosen moment re-downloaded at `height` and lined up with the
    frames that were scored, or (if that fails) the low-res download. Then only the continuous shot around
    the moment is kept, so a clip never contains the source's own cuts."""
    R = video.gray_frames(w.src, 10, ss=w.start, t=2.0)
    approx = w.sec_start + w.start
    pre = 8.0 if w.sec_start > 0 else 2.0  # long videos' sections start at a keyframe before sec_start
    a0 = max(0.0, approx - pre)
    path, tmp, moment, H, base = w.src, None, w.start, None, 0.0
    if w.vid.get("url"):
        try:
            sec = video.download_section(w.vid, a0, (approx - a0) + SEGMENT + 2.0, height)
            HH = video.gray_frames(sec["path"], 10)
            i, cost = _align(HH, R)
            if i >= 0 and cost < ALIGN_MAX:
                path, tmp, moment, H = sec["path"], sec["dir"], i / 10, HH
            else:
                log(f"footage: {height}p copy didn't line up (cost {cost:.1f}), using the scored copy", "warn", topic="film")
                shutil.rmtree(sec["dir"], ignore_errors=True)
        except Exception as e:
            log(f"footage: {height}p download failed, using the scored copy: {e}", "warn", topic="film")
    if H is None:
        base = max(0.0, w.start - 3.0)
        H = video.gray_frames(w.src, 10, ss=base, t=3.0 + SEGMENT)
    at = int(round((moment + 1.0 - base) * 10))  # middle of the scored window
    cuts = _cuts(H)
    a = max([c for c in cuts if c <= at], default=0)
    b = min([c for c in cuts if c > at], default=len(H))
    clean_from, clean_to = base + a / 10 + 0.05, base + b / 10 - 0.05
    ss = max(clean_from, moment - 1.0)
    t = max(0.4, min(clean_to, moment + SEGMENT) - ss)
    return {"path": path, "tmp": tmp, "ss": ss, "t": t, "offset": max(0.0, moment - ss), "hires": tmp is not None, "cuts": len(cuts)}


def import_chosen(pid: str, chosen: list[Window], height: int = FINAL_HEIGHT) -> None:
    """Import only the moments the edit uses, each as one clean continuous shot (no sound: films make their own)."""
    uniq = [w for w in {(w.src, w.start): w for w in chosen}.values()]
    done: dict[tuple, tuple[str, float, float]] = {}
    count = {"n": 0}

    def prep(w: Window):
        check_cancel()
        try:
            r = _prepare(w, height)
        except Exception as e:
            log(f"footage: preparing a moment failed: {e}", "warn", topic="film")
            r = {"path": w.src, "tmp": None, "ss": max(0.0, w.start - 0.3), "t": SEGMENT, "offset": 0.3, "hires": False, "cuts": 0}
        count["n"] += 1
        progress(f"Footage: fetching {height}p moments {count['n']}/{len(uniq)}", 0.6)
        return w, r

    with ThreadPoolExecutor(DOWNLOADS) as ex:
        prepared = list(ex.map(prep, uniq))
    hires = sum(1 for _, r in prepared if r["hires"])
    log(f"footage: {hires}/{len(prepared)} moments at {height}p, each trimmed to one continuous shot", topic="film")
    for k, (w, r) in enumerate(prepared):
        check_cancel()
        progress(f"Footage: importing {k + 1}/{len(prepared)}", 0.62)
        try:
            aid = node.import_file(
                pid, r["path"], ss=round(r["ss"], 3), t=round(r["t"], 3), audio=False, credit=w.video.get("credit", ""), source=w.video.get("source", ""),
                license=w.video.get("license", ""), caption=(w.seen or w.video.get("title", ""))[:300],
            )
            done[(w.src, w.start)] = (aid, r["offset"], r["t"])
        except Exception as e:
            log(f"footage import failed: {e}", "warn", topic="film")
        finally:
            if r["tmp"]:
                shutil.rmtree(r["tmp"], ignore_errors=True)
    for w in chosen:
        w.asset, w.offset, w.clean = done.get((w.src, w.start), ("", 0.0, 0.0))


def cleanup(temps: list[str]) -> None:
    for d in temps:
        shutil.rmtree(d, ignore_errors=True)  # our own temp downloads
