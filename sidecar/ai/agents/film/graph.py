"""The film graph (LangGraph): plan -> (music || media || narration) -> assemble. The three middle branches only need
the plan, so they run at the same time (MusicGen runs in its own worker process, see media/music_gen.py), and assemble waits
for all of them. Total time ~ plan + max(branches) + assemble instead of their sum."""

from __future__ import annotations

import time as _time
from typing import Any

from langgraph.graph import END, START, StateGraph

from ... import prompts
from ...context.colors import theme_from_color
from ...context.facts import brief_text
from ...core import node
from ...core.jobs import log, progress
from ...media.music_gen import MusicGen
from ...media.matching import assign_media, media_matches
from .assemble import Assembler
from .cutting import expand_shots
from ...models.film import FilmState
from .format import choose_format
from .icon_shots import icon_palette, icons_for_shots
from .plan import write_plan

# A clip offers this many distinct moments (different parts of the recording) before a cut would repeat one.
CLIP_MOMENTS = 3


def _plan_node(state: FilmState) -> dict:
    t0 = _time.time()
    pid, seconds = state["pid"], state["seconds"]
    p = node.project(pid)
    fixed_look = state["look_req"] if state["look_req"] in prompts.looks() else None
    images = sum(1 for a in p["assets"] if a["kind"] == "image")
    clips = sum(1 for a in p["assets"] if a["kind"] == "video")
    progress("Choosing how the film is told", 0.02)
    structure, voice = choose_format(state["request"], brief_text(p), state["voiceover"])
    progress("Writing the shot list", 0.04)
    plan = write_plan(p, state["request"], seconds, structure, voice, fixed_look)
    lines = [" ".join(x.split()[:17]) for x in (plan.get("voiceover") or []) if x.strip()]
    # Settled now (not at assembly) so the narration branch records with the chosen narrator in parallel.
    node.patch_project(
        pid, theme={"look": plan["look"], **(theme_from_color(plan.get("color", ""), plan.get("design")) or {})}, audioStyle="film",
        narrator={"voice": voice.voice, "speed": voice.speed} if lines and voice else None,
    )
    # No picture twice: the film has as many cuts as it has different things to show (each photo once, a few distinct
    # moments per clip, one type card per distinct tagline, the end card). With little media, fewer and longer cuts
    # rather than the same screenshot again (seen: 4 screenshots stretched over 18 cuts, 10 of them repeats).
    tags = len({t.strip().lower() for t in plan.get("taglines") or [] if t.strip()})
    # With no media at all, every picture shot shows its own icon (a different one each time).
    icon_shots = 0 if images or clips else sum(1 for x in plan["shots"][:-1] if x["kind"] != "type")
    if icon_shots:
        icons_for_shots(plan, icon_palette(state["request"]))
        icon_shots = sum(1 for x in plan["shots"][:-1] if x.get("icon"))
    supply = images + CLIP_MOMENTS * clips + tags + icon_shots + 1
    cut_sec = prompts.looks()[plan["look"]].film.cut_sec  # this look's average cut
    want = round(seconds / cut_sec)
    # An icon shot is one cut (a second icon for the same shot was mostly filler: "move", "view").
    shots = expand_shots(plan["shots"], len(plan["shots"]) if icon_shots else max(min(len(plan["shots"]), supply), min(want, supply)), structure.more_cut_acts)
    acts = " ".join(f"{a} {sum(1 for x in plan['shots'] if x['act'] == a)}" for a in structure.ids)
    log(f"film: look {plan['look']}, {len(plan['shots'])} different shots ({acts}) cut into {len(shots)} cuts, {len(lines)} narrator lines", topic="film")
    return {"structure": structure, "voice": voice, "plan": plan, "shots": shots, "lines": lines, "look": plan["look"], "timings": {"plan": round(_time.time() - t0, 1)}}


def _music_node(state: FilmState) -> dict:
    t0 = _time.time()
    s = node.settings()
    if not (s["render"].get("music", True) and s["render"].get("musicEngine", "procedural") == "musicgen"):
        return {"track": None, "timings": {"music": 0.0}}
    try:
        rel = f"audio/musicgen-{int(_time.time())}.wav"
        seconds = state["seconds"]
        # One MusicGen pass covers 30 s; only longer films need a (slower) continuation. The mix fades the end.
        music_len = min(30.0, seconds + 0.5) if seconds <= 30 else seconds + 1.0
        r = MusicGen().track(state["look"], music_len, node.asset_path(state["pid"], rel))
        track = {"rel": rel, "bpm": r["bpm"], "beats": r["beats"], "energy": r.get("energy") or []}
    except Exception as e:
        log(f"MusicGen failed, using the built-in composer: {e}", "warn", topic="film")
        track = None
    return {"track": track, "timings": {"music": round(_time.time() - t0, 1)}}


def _narration_node(state: FilmState) -> dict:
    t0 = _time.time()
    if state.get("lines"):
        try:
            node.tts(state["pid"], state["lines"])  # cached by text + voice: assembly reuses these recordings
        except Exception as e:
            log(f"narration pre-recording failed (will record at assembly): {e}", "warn", topic="film")
    return {"timings": {"narration": round(_time.time() - t0, 1)}}


def _media_node(state: FilmState) -> dict:
    """Shots are matched to the project's own photos and clips (CLIP similarity, with a penalty for reuse)."""
    t0 = _time.time()
    pid, shots, plan = state["pid"], state["shots"], state["plan"]
    media = [a for a in node.project(pid)["assets"] if a["kind"] in ("image", "video")]
    all_ids = [a["id"] for a in media if a["kind"] == "image"]
    idx = [i for i, x in enumerate(shots) if x["kind"] in ("photo", "collage")]
    win_for: dict[int, dict] = {}
    pool: dict[str, list[str]] = {}
    if media and idx:
        progress(f"Matching your {len(media)} photos and clips to the shots", 0.6)
        wants = [shots[i]["photo"] or plan["title"] for i in idx]
        descs = list(dict.fromkeys(wants))
        items, sims = media_matches(pid, media, descs)
        for i, k in zip(idx, assign_media(wants, descs, items, sims)):
            if k is None:
                continue
            it = items[k]
            if it["kind"] == "video" and shots[i]["kind"] == "photo":
                win_for[i] = {"asset": it["asset"], "start": round(it["at"], 2), "clean": it["length"]}
            elif it["kind"] == "image" and it["asset"] not in pool.setdefault(shots[i]["photo"], []):
                pool[shots[i]["photo"]].append(it["asset"])
        log(f"film: {len(win_for)} shots on your clips, {sum(map(len, pool.values()))} photo picks from {len(all_ids)} photos", topic="film")
    clips = {f"clip-{v['asset']}": v["asset"] for v in win_for.values()}
    return {"win_for": win_for, "clips": clips, "pool": pool, "all_ids": all_ids, "timings": {"media": round(_time.time() - t0, 1)}}


def _assemble_node(state: FilmState) -> dict:
    t0 = _time.time()
    result = Assembler(dict(state)).run()
    return {"result": result, "timings": {"assemble": round(_time.time() - t0, 1)}}


_GRAPH = None


def _graph():
    global _GRAPH
    if _GRAPH is None:
        g = StateGraph(FilmState)
        g.add_node("plan", _plan_node)
        g.add_node("music", _music_node)
        g.add_node("media", _media_node)
        g.add_node("narration", _narration_node)
        g.add_node("assemble", _assemble_node)
        g.add_edge(START, "plan")
        for branch in ("music", "media", "narration"):
            g.add_edge("plan", branch)
        g.add_edge(["music", "media", "narration"], "assemble")  # join: waits for all three
        g.add_edge("assemble", END)
        _GRAPH = g.compile()
    return _GRAPH


def make_film(pid: str, request: str, seconds: int = 30, look: str = "auto", voiceover: bool = False) -> dict:
    t0 = _time.time()
    start: Any = {"pid": pid, "request": request, "seconds": max(8, min(120, int(seconds))), "look_req": look, "voiceover": voiceover, "timings": {}, "notes": []}
    state = _graph().invoke(start, {"recursion_limit": 20})
    timings = {**state.get("timings", {}), "total": round(_time.time() - t0, 1)}
    log("film timings (s): " + ", ".join(f"{k} {v}" for k, v in timings.items()), topic="film")
    return {**state["result"], "timings": timings}
