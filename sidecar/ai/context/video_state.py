"""The video's current state as plain text: what the agent sees at the start of every turn."""

from __future__ import annotations

from . import templates
from .colors import color_name
from .helpers.text import clip, prop_text
from .helpers.timing import runtime
from ..models.project import Project


def video_state(p: Project, s: dict) -> str:
    blocks = {b["id"]: b["name"] for b in templates.blocks()}
    r = s["render"]
    # The project's own narrator (film mode) overrides the Settings voice.
    tts = {**s["speech"]["tts"], **(p.get("narrator") or {})}
    lines = [
        f'Project "{p["name"]}": {len(p["scenes"])} scenes, plays {round(runtime(p, s))}s (target {p["brief"]["durationSec"]}s), format {p["aspect"]}.',
        f"Colors: {color_name(p['theme']['primary'])} ({p['theme']['primary']}). Look: {p['theme'].get('look', 'clean')}. "
        f"Music: {('MusicGen track' if p.get('musicTrack') else 'on') + ' at ' + str(round(r['musicVolume'] * 100)) + '%' if r['music'] else 'off'}. "
        + (f"Voice-over: on ({tts['voice']} at {tts['speed']}x)." if p["brief"].get("voiceover", True) else "Voice-over: off (text and music only)."),
        f"Facts: {clip('; '.join([p['brief']['description'], *p['brief']['features']]), 600)}",
        "Scenes:",
    ]
    media = [a for a in p["assets"] if a["kind"] in ("image", "video")]
    if media:
        # Which scenes show each picture (unused ones are the first choice for a scene that repeats a picture).
        used = {a["id"]: [str(i + 1) for i, x in enumerate(p["scenes"]) if a["id"] in (x["props"].get("asset"), x["props"].get("asset2"))] for a in media}
        lines.insert(3, "Media: " + "; ".join(
            f'{a["id"]} ({a["kind"]}): {clip(a.get("caption") or "no description", 70)} [{"in scenes " + ",".join(used[a["id"]]) if used[a["id"]] else "unused"}]' for a in media[-8:]))
    for i, x in enumerate(p["scenes"]):
        pic = x["props"].get("asset")
        shows = f' | picture: {pic}{" (" + x["props"]["frame"] + ")" if x["props"].get("frame") and x["props"]["frame"] != "full" else ""}' if pic and pic != "none" else ""
        lines.append(f'{i + 1}. [{x["purpose"]}, {blocks.get(x["block"], x["block"])}, {x["duration"]:.1f}s] on screen: "{clip(prop_text(x["props"]), 120)}"{shows} | voice-over: "{clip(x["narration"], 110)}"')
    if not p["scenes"]:
        lines.append("(none yet: use rewrite_storyboard to write them)")
    return "\n".join(lines)
