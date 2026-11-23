"""Whole-video style: colors, look, format, music, voice, transitions, name."""

# No `from __future__ import annotations`: tool signatures use per-run Literal types that LangChain
# must resolve when it builds each tool's JSON Schema.
from typing import Annotated, Literal, Optional

from langchain_core.tools import tool

from ..context.colors import COLOR_PRESETS, color_name, theme_from_color
from ..core import node
from ..core.jobs import log, progress
from .base import ToolContext


def tools(c: ToolContext) -> list:
    pid, run, names, voices = c.pid, c.run, c.names, c.voices
    scene_at, check_image, summary, _safe = c.scene_at, c.check_image, c.summary, c.safe
    Template, Transition = c.Template, c.Transition  # noqa: N806 (per-run Literal types)

    @tool
    @_safe
    def set_colors(color: Annotated[str, f"a color name ({', '.join(COLOR_PRESETS)}) or a hex like #ff8800"]) -> str:
        """Change the video's color theme."""
        t = theme_from_color(color)
        if not t:
            return f"Error: unknown color {color!r}. Use one of {', '.join(COLOR_PRESETS)} or a hex color."
        if node.project(pid)["theme"]["primary"].lower() == t["primary"]:
            return f"The video is already {color_name(t['primary'])}."
        node.patch_project(pid, theme=t)
        run.done.append(f"Changed the colors to {color_name(t['primary'])}")
        return f"Colors changed to {color_name(t['primary'])} ({t['primary']}), with matching dark background and accents."

    @tool
    @_safe
    def set_look(look: Literal["clean", "cinematic", "hype", "noir", "dreamy", "retro", "editorial"]) -> str:
        """Change the whole video's visual style: color grade, film overlays, headline typeface and music tempo."""
        node.patch_project(pid, theme={"look": look})
        run.done.append(f"Changed the look to {look}")
        return f"Look is now {look}."

    @tool
    @_safe
    def set_format(format: Literal["landscape", "vertical", "square"]) -> str:
        """Change the video's shape: landscape 16:9 (YouTube), vertical 9:16 (Shorts, Reels, TikTok) or square 1:1."""
        aspect = {"landscape": "16:9", "vertical": "9:16", "square": "1:1"}[format]
        node.patch_project(pid, aspect=aspect)
        run.done.append(f"Changed the format to {format} ({aspect})")
        return f"Format is now {format} ({aspect})."

    @tool
    @_safe
    def set_music(on: Annotated[bool, "music on or off"], volume_percent: Annotated[Optional[int], "music volume 0-100, or omit"] = None) -> str:
        """Turn the generated soundtrack on or off, or change its volume."""
        patch: dict = {"music": on}
        if volume_percent is not None:
            patch["musicVolume"] = max(0, min(100, volume_percent)) / 100
        r = node.save_settings({"render": patch})["render"]
        msg = f"Music on at {round(r['musicVolume'] * 100)}%" if r["music"] else "Turned the music off"
        run.done.append(msg)
        return msg + ". It applies to the next export."

    @tool
    @_safe
    def set_voice(
        voice: Annotated[str, "voice name, or empty to keep the current voice"] = "",
        speed: Literal["same", "faster", "slower"] = "same",
    ) -> str:
        """Change the voice-over voice and/or speaking speed, then re-record every line."""
        tts = node.settings()["speech"]["tts"]
        patch: dict = {}
        if voice.strip():
            v = voice.strip().lower()
            match = next((x for x in voices if x.lower() == v), None) or next((x for x in voices if v in x.lower() or x.lower() in v), None)
            if not match:
                return f"Error: unknown voice {voice!r}. Available voices: {', '.join(voices)}."
            patch["voice"] = match
        if speed != "same":
            patch["speed"] = round(min(1.4, tts["speed"] + 0.1) if speed == "faster" else max(0.7, tts["speed"] - 0.1), 2)
        if not patch:
            return "Nothing to change: give a voice name or a speed."
        node.save_settings({"speech": {"tts": patch}})
        progress("Re-recording the voice-over", 0.6)
        node.voice(pid)
        t2 = node.settings()["speech"]["tts"]
        run.done.append(f"Voice set to {t2['voice']} at {t2['speed']}x")
        return f"Voice is now {t2['voice']} at {t2['speed']}x; every line was re-recorded."

    @tool
    @_safe
    def set_transition(style: Annotated[Transition, "blur dissolve, crossfade, dip to black, or zoom"], scene: Annotated[int, "scene number, or 0 for every scene"] = 0) -> str:
        """Change how scenes transition into each other."""
        p = node.project(pid)
        targets = p["scenes"] if scene == 0 else [scene_at(scene)[1]]
        for s in targets:
            node.patch_scene(pid, s["id"], {"transition": style})
        msg = f"Set every transition to {style}" if scene == 0 else f"Set scene {scene}'s transition to {style}"
        run.done.append(msg)
        return msg + "."

    @tool
    @_safe
    def rename_project(name: Annotated[str, "the new project name"]) -> str:
        """Rename the project."""
        node.patch_project(pid, name=name.strip()[:80])
        run.done.append(f'Renamed the project to "{name.strip()[:80]}"')
        return f'Project renamed to "{name.strip()[:80]}".'

    return [set_colors, set_look, set_format, set_music, set_voice, set_transition, rename_project]
