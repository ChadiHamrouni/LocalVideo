"""The video's current state as plain text: what the agent sees at the start of every turn."""

from __future__ import annotations

from ..core import node
from .colors import color_name
from .facts import clip, prop_text

# Transition lengths (must match TRANSITIONS in src/backend/model.ts); None = the Settings dissolve length.
TRANS_SEC = {
    "cut": 0.034, "flash": 0.28, "whip-left": 0.26, "whip-right": 0.26, "whip-up": 0.26, "zoom": 0.45, "blur-cut": 0.3,
    "glitch": 0.22, "pixel": 0.45, "circle": 0.5, "radial": 0.45, "wipe": 0.35, "squeeze": 0.35, "cover": 0.35,
    "diagonal": 0.45, "dissolve": 0.4, "fade-black": 0.8, "swoosh": 0.45, "blur": None, "fade": None,
}


def runtime(p: dict, s: dict) -> float:
    """What actually plays: shot durations minus the overlap of each transition."""
    r = s["render"]
    base = float(r.get("transitionSec", 0.6)) if r.get("transition", "fade") != "none" else 0.0
    total = sum(x["duration"] for x in p["scenes"])
    for x in p["scenes"][1:]:
        t = TRANS_SEC.get(x.get("transition", "blur"), None)
        total -= (t if t is not None else base) if base > 0 else 0
    return max(0.0, total)


def video_state(p: dict, s: dict) -> str:
    blocks = {b["id"]: b["name"] for b in node.blocks()}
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
        lines.insert(3, "Media: " + "; ".join(f'{a["id"]} ({a["kind"]}{", web photo" if a.get("credit") else ""}): {clip(a.get("caption") or "no description", 70)}' for a in media[-8:]))
    for i, x in enumerate(p["scenes"]):
        lines.append(f'{i + 1}. [{x["purpose"]}, {blocks.get(x["block"], x["block"])}, {x["duration"]:.1f}s] on screen: "{clip(prop_text(x["props"]), 120)}" | voice-over: "{clip(x["narration"], 110)}"')
    if not p["scenes"]:
        lines.append("(none yet: use rewrite_storyboard to write them)")
    return "\n".join(lines)
