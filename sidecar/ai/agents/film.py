"""Film mode: a music-cut launch film written as one shot list.

The small model writes the edit in a single schema-constrained call: a look, then ~6-12 *different*
shots in four acts (tease, details, drive, hero), each with a kind (photo / kinetic type / collage),
a camera move, on-screen words, a transition and a length in beats. Code does everything else
deterministically: repairs (no repeats, story order, title only on the end card), cutting each shot
into 1-3 quick cuts, beat timing (every cut lands on the music's beat; the drive act starts where the
music lifts), footage matching, and scene assembly.
"""

from __future__ import annotations

import math
import re

from ..media import footage as footage_src
from ..media import music_gen, see, video, vision, web
from .. import memory, prompts
from ..core import node
from ..context.facts import brief_text, clip
from ..core.jobs import check_cancel, log, progress
from ..core.llm import structured

# Trailer narrator: the deepest Pocket TTS voice by measured median pitch (jean ~100 Hz; bill_boerst 109, george 111), read a little slower.
NARRATOR_VOICE = "jean"

LOOKS = ["clean", "cinematic", "hype", "noir", "dreamy", "retro", "editorial"]
BPM = {"clean": 104, "cinematic": 92, "hype": 128, "noir": 84, "dreamy": 88, "retro": 112, "editorial": 96}
CAMERAS = ["dolly-in", "dolly-out", "crash-zoom", "whip-in", "orbit", "dutch", "handheld", "rack-focus", "truck-left", "truck-right", "crane-up", "speed-ramp", "push-through"]
TEXT_STYLES = ["none", "slam", "lower", "corner", "outline", "split"]
TYPE_STYLES = ["slam", "stack", "mask", "outline", "marquee", "glitch"]
# Transitions that suit a music-cut film, with their lengths (must match TRANSITIONS in src/backend/model.ts).
TRANS_SEC = {
    "cut": 0.034, "flash": 0.28, "whip-left": 0.26, "whip-right": 0.26, "whip-up": 0.26, "zoom": 0.45, "blur-cut": 0.3,
    "glitch": 0.22, "pixel": 0.45, "circle": 0.5, "radial": 0.45, "wipe": 0.35, "squeeze": 0.35, "cover": 0.35,
    "diagonal": 0.45, "dissolve": 0.4, "fade-black": 0.8, "blur": None, "fade": None,
}

STYLE_HINTS = {k: v["style"] for k, v in prompts.looks().items()}
# The story, in order: mystery -> craft -> the car moving -> the big reveal (then the title card).
ACTS = ["tease", "details", "drive", "hero"]
# Average cut length per look: the model's shots are cut into about seconds / CUT_SEC cuts.
CUT_SEC = {"hype": 1.0, "cinematic": 1.45, "noir": 1.6, "dreamy": 1.7, "retro": 1.2, "editorial": 1.4, "clean": 1.3}
# Camera moves for the extra cuts of one shot (tighter, sideways, handheld: coverage of the same scene).
PUNCH = ["crash-zoom", "truck-left", "dolly-out", "handheld", "truck-right", "dutch", "crane-up"]
_FILLER = {"kind": "photo", "photo": "", "camera": "dolly-in", "text": "", "text_style": "none", "type_style": "slam", "transition": "cut", "beats": 2, "act": "details"}


def _schema(n_lo: int, n_hi: int, look: str | None, vo_lines: int = 0) -> dict:
    shot = {
        "type": "object",
        "properties": {
            "act": {"type": "string", "enum": ACTS},
            "kind": {"type": "string", "enum": ["photo", "type", "collage"]},
            "photo": {"type": "string", "maxLength": 50, "description": "what the photo shows, 2-5 plain words (empty for type)"},
            "camera": {"type": "string", "enum": CAMERAS},
            "text": {"type": "string", "maxLength": 40, "description": "on-screen words, 0-5 words"},
            "text_style": {"type": "string", "enum": TEXT_STYLES},
            "type_style": {"type": "string", "enum": TYPE_STYLES},
            "transition": {"type": "string", "enum": list(TRANS_SEC)},
            "beats": {"type": "integer", "minimum": 1, "maximum": 8},
        },
        "required": ["act", "kind", "photo", "camera", "text", "text_style", "type_style", "transition", "beats"],
    }
    return {
        "type": "object",
        "properties": {
            "look": {"type": "string", "enum": [look] if look else LOOKS},
            "title": {"type": "string", "maxLength": 32, "description": "the product or film title for the end card"},
            "taglines": {"type": "array", "minItems": 3, "maxItems": 6, "description": "distinct 2-4 word on-screen taglines for the type shots (not the title)",
                         "items": {"type": "string", "maxLength": 32}},
            "color": {"type": "string", "enum": ["red", "orange", "amber", "yellow", "lime", "green", "emerald", "teal", "cyan", "sky", "blue", "indigo", "purple", "pink", "rose", "gold", "white"], "description": "the brand or mood color"},
            "shots": {"type": "array", "minItems": n_lo, "maxItems": n_hi, "items": shot},
            **({"voiceover": {"type": "array", "minItems": max(3, vo_lines - 1), "maxItems": vo_lines + 1, "description": "the narrator's lines in order; the last is only the title",
                              "items": {"type": "string", "maxLength": 120}}} if vo_lines else {}),
        },
        "required": ["look", "title", "taglines", "color", "shots", *(["voiceover"] if vo_lines else [])],
    }


def _words(s: str) -> list[str]:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).split()


def _says_title(text: str, title: str) -> bool:
    """Does the text say the title (or a run of its words, like "Aperta" for "LaFerrari Aperta")?"""
    a, b = _words(text), _words(title)
    if not a or not b:
        return False
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return any(long_[i : i + len(short)] == short for i in range(len(long_) - len(short) + 1))


def _clean_desc(s: str) -> str:
    # Small models sometimes trail a stray token after every description ("..., d6").
    return re.sub(r"(,\s*|\s+)[a-z]\d{1,2}\s*$", "", s.strip(), flags=re.I).strip()


def _repair(plan: dict, n_lo: int) -> tuple[dict, list[str]]:
    errs: list[str] = []
    title = plan["title"].strip()
    shots: list[dict] = []
    seen: set[tuple] = set()
    for s in plan["shots"]:
        s["act"] = s.get("act") if s.get("act") in ACTS else "details"
        s["photo"] = _clean_desc(s.get("photo", ""))
        # Small models write "none"/"n/a" into text fields they mean to leave empty.
        if s["text"].strip().lower() in ("none", "n/a", "null", "empty", "-", "no text"):
            s["text"] = ""
            if s["kind"] != "type":
                s["text_style"] = "none"
        if s["kind"] != "type" and not s["photo"].strip():
            s["photo"] = title
        # The title belongs to the end card only (added last): saying it mid-film spends the reveal.
        if _says_title(s["text"], title):
            if s["kind"] == "type":
                continue
            s["text"], s["text_style"] = "", "none"
        # Small models pad a long list by copying it: every shot must show something new.
        key = (s["kind"], " ".join(_words(s["text"] if s["kind"] == "type" else s["photo"])))
        if key[1] and key in seen:
            continue
        seen.add(key)
        shots.append(s)
    if len(shots) < 4:
        errs.append(f"write at least {n_lo} different shots and never repeat a shot")
    # The car has to move before the reveal: shots that describe motion belong to the drive act, and if there
    # are none, two driving shots are added. The reveal needs a hero shot.
    if not any(s["act"] == "drive" and s["kind"] == "photo" for s in shots):
        for s in shots:
            if s["kind"] == "photo" and s["act"] != "tease" and re.search(r"\b(rolling|tracking|driv\w*|speed|highway|motion|chase|drift\w*)\b", s["photo"], re.I):
                s["act"] = "drive"
    if not any(s["act"] == "drive" and s["kind"] == "photo" for s in shots):
        have = {" ".join(_words(s["photo"])) for s in shots}
        shots += [
            {**_FILLER, "photo": d, "act": "drive", "camera": c}
            for d, c in (("rolling shot at speed", "truck-left"), ("hero tracking shot on a road", "handheld"))
            if " ".join(_words(d)) not in have
        ]
    if not any(s["act"] == "hero" and s["kind"] == "photo" for s in shots):
        shots.append({**_FILLER, "photo": "low angle front hero shot", "act": "hero", "beats": 3})
    # Story order: tease -> details -> drive -> hero (stable within an act).
    shots.sort(key=lambda s: ACTS.index(s["act"]))
    plan["shots"] = shots
    # Variety is a rule of editing, enforced in code: no camera move twice in a row, no wall of type.
    for i in range(1, len(shots)):
        if shots[i]["camera"] == shots[i - 1]["camera"]:
            shots[i]["camera"] = CAMERAS[(CAMERAS.index(shots[i]["camera"]) + 3 + i) % len(CAMERAS)]
        if shots[i]["kind"] == "type" and shots[i - 1]["kind"] == "type":
            shots[i]["kind"] = "photo"
            shots[i]["photo"] = shots[i]["photo"] or shots[i - 1]["photo"] or title

    # Quotas: no camera move on more than ~22% of shots, flashes/glitches on at most 30% of cuts.
    cap = max(2, -(-len(shots) * 22 // 100))
    used: dict[str, int] = {}
    for i, x in enumerate(shots):
        if used.get(x["camera"], 0) >= cap:
            options = sorted((c for c in CAMERAS if c != (shots[i - 1]["camera"] if i else "")), key=lambda c: (used.get(c, 0), (CAMERAS.index(c) * 7 + i) % len(CAMERAS)))
            x["camera"] = options[0]
        used[x["camera"]] = used.get(x["camera"], 0) + 1
    loud = [i for i, x in enumerate(shots) if x["transition"] in ("flash", "glitch")]
    for j, i in enumerate(loud):
        if j >= max(2, len(shots) * 3 // 10) or (j % 2 == 1):
            shots[i]["transition"] = "cut"
    # On-screen words: each line appears once (type cards and words over footage), never the title.
    tags = [t.strip() for t in plan.get("taglines") or [] if t.strip() and not _says_title(t, title)]
    seen_txt: set[str] = set()
    for s in shots:
        t = s["text"].strip().lower()
        if s["kind"] == "type":
            if not t or t in seen_txt:
                fresh = next((x for x in tags if x.lower() not in seen_txt), "")
                if fresh:
                    s["text"] = fresh
                else:  # nothing new to say: show footage instead
                    s["kind"], s["text"], s["text_style"] = "photo", "", "none"
                    s["photo"] = s["photo"] or "hero tracking shot on a road"
                    continue
        elif t and t in seen_txt:
            s["text"], s["text_style"] = "", "none"
            continue
        if s["text"].strip():
            seen_txt.add(s["text"].strip().lower())
    # Narrator lines carry the story: 6+ words each (the last one is just the title).
    vo = plan.get("voiceover") or []
    short_lines = [x for x in vo[:-1] if len(x.split()) < 6]
    if short_lines:
        errs.append(f"each voiceover line except the last needs 6 to 14 words; too short: {short_lines[:3]}")
    # Section accents: a run of identical transitions gets the look's accent every few shots.
    accents = {
        "hype": ["flash", "whip-left", "glitch", "whip-right", "zoom"], "cinematic": ["blur", "dissolve", "whip-left", "blur-cut"],
        "noir": ["dissolve", "blur-cut", "blur"], "dreamy": ["blur", "dissolve", "fade"], "retro": ["pixel", "glitch", "zoom", "squeeze"],
        "editorial": ["wipe", "cover", "squeeze", "diagonal"], "clean": ["whip-left", "zoom", "blur", "flash"],
    }.get(plan["look"], ["whip-left", "flash", "blur"])
    if len({x["transition"] for x in shots}) <= 2:
        for i in range(3, len(shots), 4):
            shots[i]["transition"] = accents[(i // 4) % len(accents)]
    # Rhythm of kinds: a typographic beat every ~5 shots, one collage per ~10, if the model wrote none.
    if not any(x["kind"] == "type" for x in shots[:-1]):
        for i in range(4, len(shots) - 1, 5):
            tag = next((t for t in plan.get("taglines") or [] if t.strip() and t.strip().lower() not in {x["text"].strip().lower() for x in shots}), "")
            if not tag:
                break
            shots[i]["kind"] = "type"
            shots[i]["text"] = tag
            shots[i]["type_style"] = ["stack", "slam", "outline", "glitch", "marquee"][(i // 5) % 5]
    if not any(x["kind"] == "collage" for x in shots) and len(shots) >= 10:
        shots[len(shots) // 2]["kind"] = "collage"
    # Open on footage, never on a text card (and the music's intro before its first beat plays over it).
    if shots and shots[0]["kind"] != "photo":
        j = next((i for i, x in enumerate(shots) if x["kind"] == "photo"), None)
        if j is not None:
            shots[0], shots[j] = shots[j], shots[0]
    # Fade to black is a chapter break: only between acts (mid-act it stops the film dead).
    for i in range(1, len(shots)):
        if shots[i]["transition"] == "fade-black" and shots[i]["act"] == shots[i - 1]["act"]:
            shots[i]["transition"] = "dissolve"
    # End on the title card (the only place the title appears), after a white flash.
    shots.append({"kind": "type", "photo": "", "camera": "dolly-in", "text": title, "text_style": "slam", "type_style": "title", "transition": "flash", "beats": 4, "act": "hero"})
    return plan, errs


def _expand(shots: list[dict], n_cuts: int) -> list[dict]:
    """Coverage: the model writes each idea once; code cuts photo shots into 1-3 quick cuts (the same scene from
    other angles, tighter or sideways) until the film has about n_cuts cuts. Montage acts (details, drive) take
    the extra cuts first; the opening shot and the end card stay single."""
    body, end = shots[:-1], shots[-1:]
    parts = [1] * len(body)
    can = [i for i, s in enumerate(body) if s["kind"] == "photo" and i > 0]
    pref = [i for i in can if body[i]["act"] in ("details", "drive")] + [i for i in can if body[i]["act"] not in ("details", "drive")]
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


def _fit_beats(shots: list[dict], total_beats: int) -> None:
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


def _lift_beat(energy: list[float], lo: int, hi: int) -> int | None:
    """The beat in [lo, hi] where the music lifts most: the next 4 beats louder than the previous 4."""
    best, best_k = None, None
    for k in range(max(4, lo), min(hi, len(energy) - 4) + 1):
        rise = sum(energy[k : k + 4]) / 4 - sum(energy[k - 4 : k]) / 4
        if best is None or rise > best:
            best, best_k = rise, k
    return best_k


def _allocate_beats(shots: list[dict], total: int, beat: float, last_line: str, energy: list[float]) -> int | None:
    """Shot lengths in whole beats. The end card holds the title line plus ~2.5 s of silence-on-screen; when the
    track has a lift (a clear rise in loudness 35-70% in), the drive act starts on it. Returns that beat."""
    words = len(last_line.split())
    need = max(2, math.ceil(((words / 2.3) + 2.6 if words else 2.8) / beat))
    body = shots[:-1]
    need = max(1, min(need, total - len(body)))
    avail = total - need
    d0 = next((i for i, x in enumerate(body) if x.get("act") in ("drive", "hero")), None)
    lift = _lift_beat(energy, int(avail * 0.35), int(avail * 0.7)) if energy and d0 else None
    if lift is not None and d0 is not None and 0 < d0 < len(body):
        lift = max(d0, min(lift, avail - (len(body) - d0)))
        _fit_beats(body[:d0], lift)
        _fit_beats(body[d0:], avail - lift)
    else:
        lift = None
        _fit_beats(body, avail)
    shots[-1]["beats"] = need
    return lift


STOP = set("a an the of in on at with and or for from to car cars new its his her their this that very".split())


def _short_queries(desc: str, subject: str) -> list[str]:
    """Openverse matches every word, so long descriptions find nothing: subject + key nouns (usually last)."""
    subj = subject.strip()
    words = [w for w in re.findall(r"[a-zA-Z0-9-]+", desc.lower()) if w not in STOP and w not in subj.lower().split()]
    out = []
    if words:
        out.append(f"{subj} {' '.join(words[-2:])}".strip())
        out.append(f"{subj} {words[-1]}".strip())
    out.append(subj or desc)
    return list(dict.fromkeys(q for q in out if q))


def _find_photos(query: str, subject: str, aspect: str, used: set[str], want: int, page: int = 1) -> list[dict]:
    """Up to `want` photos for one shot description that pass the vision checks (real photo, on topic, no overlays)."""
    got: list[dict] = []
    attempts = _short_queries(query, subject)
    for k, attempt in enumerate(attempts):
        # The broad fallback (subject alone) is shared by every shot: read a different page for each.
        pg = page if k == len(attempts) - 1 else 1
        try:
            cands = web.find_images(attempt, 12, aspect, pg) or web.find_images(attempt, 12, None, pg)
        except Exception as e:
            log(f"photo search '{attempt}' failed: {e}", "warn")
            continue
        fresh = [c for c in cands if c["source"] not in used]
        imgs = []
        for c in fresh:
            check_cancel()
            try:
                imgs.append((c, see.from_b64(web.thumbnail_b64(c["thumbnail"]))))
            except Exception:
                continue
        if not imgs:
            continue
        js = see.judge(see.embed_images([im for _, im in imgs]), f"{subject} {query}".strip())
        for (c, _), j in sorted(zip(imgs, js), key=lambda cj: -see.quality(cj[1])):
            if see.usable(j) and j["graphic"] < 0.85:
                got.append({**c, "seen": c["title"]})
                used.add(c["source"])
                if len(got) >= want:
                    return got
        if got:
            return got
    return got




# ---------------------------------------------------------------- the film graph (LangGraph)
# plan -> (music || footage || narration) -> assemble. The three middle branches only need the plan, so
# they run at the same time; each holds its own resource permit (see footage.py / music_gen.py), and
# assemble waits for all of them. Total time ~ plan + max(branches) + assemble instead of their sum.
import operator  # noqa: E402
import time as _time  # noqa: E402
from typing import Annotated, Any, TypedDict  # noqa: E402

from langgraph.graph import END, START, StateGraph  # noqa: E402


def _merge(a: dict | None, b: dict | None) -> dict:
    return {**(a or {}), **(b or {})}


class FilmState(TypedDict, total=False):
    pid: str
    request: str
    seconds: int
    look_req: str
    subject: str
    footage: str
    voiceover: bool
    plan: dict
    shots: list
    lines: list
    look: str
    track: Any
    win_for: dict
    clips: dict
    pool: dict
    all_ids: list
    result: dict
    timings: Annotated[dict, _merge]
    notes: Annotated[list, operator.add]


def _t0() -> float:
    return _time.time()


def _plan_node(st: FilmState) -> dict:
    t0 = _t0()
    pid, seconds = st["pid"], st["seconds"]
    p = node.project(pid)
    fixed_look = st["look_req"] if st["look_req"] in LOOKS else None
    # Different shots the model writes (code cuts each into 1-3 cuts). Asking a 4B model for ~20 made it
    # write 10 and copy them to reach the count.
    n = max(6, min(12, round(seconds / 3.3)))
    n_lo, n_hi = max(5, n - 2), n + 3
    vo_lines = max(4, min(9, round(seconds / 4.3))) if st["voiceover"] else 0
    subject = st["subject"]
    progress("Writing the shot list", 0.04)
    look_help = "\n".join(f"- {k}: {v}" for k, v in STYLE_HINTS.items()) if not fixed_look else f"Look: {fixed_look}: {STYLE_HINTS[fixed_look]}"
    plan = structured(
        "planner",
        task="film-shots",
        system=prompts.text("film_director"),
        prompt=f"""Request: {st["request"]}
{f"Subject of the photos: {subject}" if subject else ""}
Facts and context: {clip(brief_text(p), 600)}{memory.notes_block()}
Length: {seconds} seconds. Write about {n} DIFFERENT shots: the editor cuts each one into several quick cuts on the beat, so never repeat a shot to fill time.
Tell it in four acts, in this order, and set "act" on every shot:
- tease (2 shots): mystery, darkness, glimpses of the car
- details (2-3 shots): craft close-ups
- drive (2-4 shots): the car moving at speed, rolling and tracking shots
- hero (1 shot): the big wide reveal just before the title
The title card is added at the end automatically: never put the title or the product name in "text".
Choose a look:
{look_help}
{prompts.text("film_shots")}
Mix close-ups and wide shots, outside and inside views, details and hero shots. Use "text" sparingly: most photo shots have no text (text_style none).
Beats: 1-2 for fast cuts, 3-4 for hero moments, up to 8 for the finale.
Taglines: 3-6 distinct 2-4 word lines for the type shots, each saying something different (never the title).
{f'Voiceover: write {vo_lines} narrator lines, each 7 to 14 words, slow and dramatic like a movie-trailer narrator, telling one story that builds to the reveal. The final line is only the title.' if vo_lines else 'There is no narrator.'}""",
        schema=_schema(n_lo, n_hi, fixed_look, vo_lines),
        check=lambda v: _repair(v, n_lo),
    )
    lines = [" ".join(x.split()[:17]) for x in (plan.get("voiceover") or []) if x.strip()]
    from ..context.colors import theme_from_color

    # Settled now (not at assembly) so the narration branch records with the right voice in parallel.
    node.patch_project(
        pid, theme={"look": plan["look"], **(theme_from_color(plan.get("color", "")) or {})}, audioStyle="film",
        narrator={"voice": NARRATOR_VOICE, "speed": 0.9} if lines else None,
    )
    shots = _expand(plan["shots"], max(len(plan["shots"]), round(seconds / CUT_SEC.get(plan["look"], 1.4))))
    acts = " ".join(f"{a} {sum(1 for x in plan['shots'] if x['act'] == a)}" for a in ACTS)
    log(f"film: look {plan['look']}, {len(plan['shots'])} different shots ({acts}) cut into {len(shots)} cuts, {len(lines)} narrator lines", topic="film")
    return {"plan": plan, "shots": shots, "lines": lines, "look": plan["look"], "timings": {"plan": round(_time.time() - t0, 1)}}


def _music_node(st: FilmState) -> dict:
    t0 = _t0()
    s = node.settings()
    if not (s["render"].get("music", True) and s["render"].get("musicEngine", "musicgen") == "musicgen"):
        return {"track": None, "timings": {"music": 0.0}}
    try:
        rel = f"audio/musicgen-{int(_time.time())}.wav"
        seconds = st["seconds"]
        # One MusicGen pass covers 30 s; only longer films need a (slower) continuation. The mix fades the end.
        music_len = min(30.0, seconds + 0.5) if seconds <= 30 else seconds + 1.0
        r = music_gen.generate(music_gen.PROMPTS.get(st["look"], music_gen.PROMPTS["clean"]), music_len, node.asset_path(st["pid"], rel))
        tempo = r["tempo"]
        while tempo < 70:
            tempo *= 2
        while tempo > 180:
            tempo /= 2
        track = {"rel": rel, "bpm": round(tempo, 2), "beats": r["beats"], "energy": r.get("energy") or []}
    except Exception as e:
        log(f"MusicGen failed, using the built-in composer: {e}", "warn", topic="film")
        track = None
    return {"track": track, "timings": {"music": round(_time.time() - t0, 1)}}


def _narration_node(st: FilmState) -> dict:
    t0 = _t0()
    if st.get("lines"):
        try:
            node.tts(st["pid"], st["lines"])  # cached by text + voice: assembly reuses these recordings
        except Exception as e:
            log(f"narration pre-recording failed (will record at assembly): {e}", "warn", topic="film")
    return {"timings": {"narration": round(_time.time() - t0, 1)}}


def _footage_node(st: FilmState) -> dict:
    t0 = _t0()
    pid, shots, plan, subject, mode = st["pid"], st["shots"], st["plan"], st["subject"], st["footage"]
    p = node.project(pid)
    s = node.settings()
    a = s["assistant"]
    aspect = {"16:9": "landscape", "9:16": "portrait", "1:1": "square"}[p["aspect"]]
    used = {x.get("source") for x in p["assets"]}
    wanted: dict[str, int] = {}
    for x in shots:
        if x["kind"] == "collage":
            wanted[x["photo"]] = max(wanted.get(x["photo"], 0), 2)
        elif x["kind"] == "photo":
            wanted[x["photo"]] = max(wanted.get(x["photo"], 0), 1)
    queries = list(wanted)[:10]
    win_for: dict[int, dict] = {}
    clips: dict[str, str] = {}
    temps: list[str] = []
    try:
        if mode in ("video", "mixed") and a.get("videoClips", True):
            subj = subject or plan["title"]
            shot_idx = [i for i, x in enumerate(shots) if x["kind"] == "photo"]
            people_ok = bool(re.search(r"\b(people|person|driver|man|woman|crowd|hands?)\b", st["request"], re.I))
            descs = list(dict.fromkeys(shots[i]["photo"] for i in shot_idx))
            windows, temps = footage_src.gather(subj, descs, 8 if mode == "video" else 5, int(a.get("clipHeight", 480)), people_ok)
            log(f"film: {len(windows)} usable footage moments from {len({w.src for w in windows})} clips", topic="film")
            if windows:
                if mode == "mixed":
                    shot_idx = shot_idx[: max(1, len(windows))]
                # One car through the whole film: the color the request names, else the one most footage shows.
                hero = footage_src.hero_color(windows, st["request"])
                chosen = footage_src.choose(
                    windows, [shots[i]["photo"] for i in shot_idx], subj,
                    [shots[i].get("act", "") for i in shot_idx], [shots[i].get("group", i) for i in shot_idx], hero,
                )
                footage_src.import_chosen(pid, [w for w in chosen if w])  # re-downloads only the chosen moments
                win_for = {i: {"asset": w.asset, "start": w.offset, "clean": w.clean} for i, w in zip(shot_idx, chosen) if w and w.asset}
                clips = {f"clip-{v['asset']}": v["asset"] for v in win_for.values()}
                if hero:
                    from ..context.colors import theme_from_color

                    match_n = sum(1 for w in chosen if w and w.colors.get(hero, 0) > 0.5)
                    log(f"film: hero car {hero} ({match_n}/{len(win_for)} shots show it), theme {footage_src.HERO_THEME[hero]}", topic="film")
                    node.patch_project(pid, theme=theme_from_color(footage_src.HERO_THEME[hero]))
    finally:
        footage_src.cleanup(temps)
    pool: dict[str, list[str]] = {}
    all_ids: list[str] = []
    photo_queries = [q for q in queries if not any(shots[i]["photo"] == q for i in win_for) or wanted[q] > 1] if mode != "video" or not win_for else []
    for k, q in enumerate(photo_queries):
        progress(f"Finding photos {k + 1}/{len(photo_queries)}: {clip(q, 40)}", 0.6)
        for c in _find_photos(q, subject or plan["title"], aspect, used, wanted[q], page=1 + k % 4):
            try:
                r = node.import_image(pid, c["url"], c["credit"], c["source"], c["license"])
                node.patch_asset(pid, r["assetId"], caption=c["seen"], category="photo")
                pool.setdefault(q, []).append(r["assetId"])
                all_ids.append(r["assetId"])
            except Exception as e:
                log(f"photo import failed: {e}", "warn", topic="film")
    return {"win_for": win_for, "clips": clips, "pool": pool, "all_ids": all_ids, "timings": {"footage": round(_time.time() - t0, 1)}}


def _assemble_node(st: FilmState) -> dict:
    t0 = _t0()
    pid, seconds, plan, look = st["pid"], st["seconds"], st["plan"], st["look"]
    shots, lines, track = st["shots"], st["lines"], st.get("track")
    win_for, clips, pool, all_ids = st.get("win_for", {}), st.get("clips", {}), st.get("pool", {}), st.get("all_ids", [])
    s = node.settings()
    bpm = track["bpm"] if track else BPM[look]
    beat = 60.0 / bpm
    # Few photos for many shots: alternate in kinetic type (with taglines) rather than repeating one picture.
    photo_shots = [i for i, x in enumerate(shots[:-1]) if x["kind"] == "photo" and i not in win_for]
    if all_ids and len(photo_shots) > 2.5 * len(all_ids):
        tags = [t for t in plan.get("taglines") or [] if t.strip()]
        for j, i in enumerate(photo_shots):
            if j % 3 == 2 and tags:
                shots[i]["kind"], shots[i]["text"] = "type", tags[(j // 3) % len(tags)]
                shots[i]["type_style"] = ["mask", "stack", "slam", "outline"][j % 4]
    # Cut points come from the track's detected beats (the edit is cut to the music), else a fixed grid.
    grid = [b for b in (track["beats"] if track else []) if b < seconds + 1]
    offset = grid[0] if grid else 0.0

    def B(k: int) -> float:
        if grid and k < len(grid):
            return grid[k]
        base = grid[-1] if grid else offset
        return base + (k - (len(grid) - 1 if grid else 0)) * beat

    total_beats = max(len(shots) + 2, sum(1 for b in grid if b <= seconds) if grid else round(seconds / beat))
    lift = _allocate_beats(shots, total_beats, beat, lines[-1] if lines else "", (track or {}).get("energy") or [])
    if lift is not None:
        log(f"film: drive act starts on the music's lift (beat {lift}, {B(lift):.1f}s)", topic="film")
    progress("Cutting the film", 0.82)
    base_T = float(s["render"]["transitionSec"]) if s["render"]["transition"] != "none" else 0.0
    tsec = lambda t: (TRANS_SEC.get(t) if TRANS_SEC.get(t) is not None else base_T)  # noqa: E731
    node.patch_project(
        pid, clearScenes=True, status="planning", brief={"voiceover": bool(lines), "durationSec": seconds},
        musicTrack={"file": track["rel"], "bpm": track["bpm"], "offset": offset} if track else None,
    )
    cum, starts = 0, []
    for x in shots:
        starts.append(0.0 if not starts else B(cum))
        cum += x["beats"]
    end_t = B(cum)
    # Narration: lines follow each other (never overlapping, ~2.3 words/s at 0.9 speed); the title line lands on the final shot.
    vo_at: dict[int, str] = {}
    cursor = 0.3
    for line in lines[:-1]:
        i = next((j for j in range(len(shots) - 1) if starts[j] >= cursor and j not in vo_at), None)
        if i is None:
            break
        vo_at[i] = line
        cursor = starts[i] + len(line.split()) / 2.3 + 0.7
    if lines:
        vo_at[len(shots) - 1] = lines[-1]
    # Speed: real time by default. Slow motion only for the biggest moments: the longest drive cut and the
    # longest hero cut (one of them in fast looks). Everything in slow motion read as a slideshow.
    span = lambda i: (starts[i + 1] if i + 1 < len(shots) else end_t) - starts[i]  # noqa: E731
    slow_set: list[int] = []
    for act in ("hero", "drive"):
        cand = [i for i in win_for if shots[i].get("act") == act and span(i) >= 1.6]
        if cand:
            slow_set.append(max(cand, key=span))
    slow_set = slow_set[: 2 if look in ("cinematic", "noir", "dreamy", "clean", "editorial") else 1]
    used_until: dict[str, float] = {}
    # End card backdrop: the hero shot's footage (else any clip).
    hero_assets = [win_for[i]["asset"] for i in sorted(win_for) if shots[i].get("act") == "hero"]
    end_back = (hero_assets or [v["asset"] for v in win_for.values()] or all_ids or ["none"])[-1]
    rot = 0
    layouts = ["triptych", "layers", "split", "mosaic"]
    for i, x in enumerate(shots):
        check_cancel()
        nxt = shots[i + 1]["transition"] if i + 1 < len(shots) else None
        nxt_start = starts[i + 1] if i + 1 < len(shots) else end_t
        hold = round(nxt_start - starts[i] + (tsec(nxt) if nxt else 0), 3)
        mine = pool.get(x["photo"]) or []

        def pick(k: int = 0) -> str:
            nonlocal rot
            src = mine or all_ids
            if not src:
                return "none"
            rot += 1
            return src[(k + rot) % len(src)]

        is_end = i == len(shots) - 1
        kind = x["kind"]
        if kind == "collage" and len(set(mine + all_ids)) < 2:
            kind = "photo"
        if kind == "type" and not is_end and not x["text"].strip():
            kind = "photo"  # never fall back to the title mid-film
        w = win_for.get(i)
        if kind == "photo" and not w and not all_ids:
            kind = "type" if x["text"] else "photo"
            if kind == "photo" and win_for:  # borrow footage rather than show an empty frame
                w = list(win_for.values())[i % len(win_for)]
        if kind == "photo" and w:
            rate = 0.5 if i in slow_set else (1.6 if look == "hype" and x["beats"] <= 1 and x.get("act") == "drive" else 1.0)
            clean = float(w.get("clean") or 0.0)
            # Play from the scored moment, or right after what an earlier cut already showed of this clip;
            # stay inside the clip (one continuous shot) and slow down rather than run past its end.
            s0 = used_until.get(w["asset"], w["start"])
            if clean:
                if s0 + hold * rate > clean:
                    s0 = w["start"] if w["start"] + hold * rate <= clean else max(0.0, clean - hold * rate)
                if hold * rate > clean and rate >= 1 and hold * 0.5 <= clean:
                    rate, s0 = 0.5, max(0.0, min(w["start"], clean - hold * 0.5))
            used_until[w["asset"]] = s0 + hold * rate
            block, props = "shot", {
                "asset": w["asset"], "camera": x["camera"], "text": x["text"] if x["text_style"] != "none" else "", "textStyle": x["text_style"],
                "focus": "center", "start": round(s0, 2), "speed": {0.5: "slow", 1.6: "fast"}.get(rate, "normal"),
            }
        elif kind == "photo":
            block, props = "shot", {"asset": pick(), "camera": x["camera"], "text": x["text"] if x["text_style"] != "none" else "", "textStyle": x["text_style"], "focus": "center"}
        elif kind == "collage":
            src = list(dict.fromkeys((mine or []) + all_ids))
            props = {"assets": src[:3] if len(src) >= 3 else src[:2], "layout": layouts[i % len(layouts)], "text": x["text"]}
            block = "collage"
        elif is_end:
            # The end card: the title, big and centred, over the hero shot.
            block, props = "type", {"text": plan["title"][:60], "style": "title", "asset": end_back}
        else:
            style = x["type_style"] if x["type_style"] != "title" else "stack"
            if style == "mask" and not all_ids:
                style = "stack"  # image-filled letters need an image
            backs = (all_ids if style == "mask" else list(clips.values()) + all_ids) or ["none"]
            block, props = "type", {"text": x["text"][:60], "style": style, "asset": backs[i % len(backs)]}
        purpose = "hook" if i == 0 else "cta" if i == len(shots) - 1 else "feature"
        node.add_scene(pid, {
            "purpose": purpose, "message": clip(x["photo"] or x["text"] or plan["title"], 120) or "Shot", "block": block, "props": props,
            "narration": vo_at.get(i, ""), "voSpill": i in vo_at, "voice": False, "hold": hold, "transition": x["transition"] if i > 0 else "cut",
        })
    progress("Mixing music and narration", 0.9)
    try:
        node.music(pid)
    except Exception as e:
        log(f"music failed: {e}", "warn", topic="film")
    if vo_at:
        try:
            node.voice(pid)  # recordings come from the narration branch's cache
        except Exception as e:
            log(f"voice-over failed: {e}", "warn", topic="film")
    node.patch_project(pid, status="ready")
    try:
        r = node.prerender(pid)  # shots render in the background now; Export then only mixes
        log(f"pre-rendering {r.get('scenes', 0)} shots in the background", topic="film")
    except Exception as e:
        log(f"pre-render not started: {e}", "warn", topic="film")
    result = {
        "look": look, "shots": len(shots), "photos": len(all_ids), "clips": len(set(clips.values())), "bpm": round(bpm), "runtime": end_t,
        "title": plan["title"], "lines": len(vo_at), "music": "MusicGen" if track else "built-in composer",
    }
    return {"result": result, "timings": {"assemble": round(_time.time() - t0, 1)}}


_GRAPH = None


def _graph():
    global _GRAPH
    if _GRAPH is None:
        g = StateGraph(FilmState)
        g.add_node("plan", _plan_node)
        g.add_node("music", _music_node)
        g.add_node("footage", _footage_node)
        g.add_node("narration", _narration_node)
        g.add_node("assemble", _assemble_node)
        g.add_edge(START, "plan")
        for branch in ("music", "footage", "narration"):
            g.add_edge("plan", branch)
        g.add_edge(["music", "footage", "narration"], "assemble")  # join: waits for all three
        g.add_edge("assemble", END)
        _GRAPH = g.compile()
    return _GRAPH


def make_film(pid: str, request: str, seconds: int = 30, look: str = "auto", subject: str = "", footage: str = "mixed", voiceover: bool = False) -> dict:
    t0 = _time.time()
    state = _graph().invoke(
        {"pid": pid, "request": request, "seconds": max(8, min(120, int(seconds))), "look_req": look, "subject": subject, "footage": footage, "voiceover": voiceover, "timings": {}, "notes": []},
        {"recursion_limit": 20},
    )
    timings = {**state.get("timings", {}), "total": round(_time.time() - t0, 1)}
    log("film timings (s): " + ", ".join(f"{k} {v}" for k, v in timings.items()), topic="film")
    return {**state["result"], "timings": timings}
