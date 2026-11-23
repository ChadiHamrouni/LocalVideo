"""The chat agent's tools, grouped by area. build_tools() assembles them for one run."""

from . import animation, media, production, research, scenes, style
from .base import Run, ToolContext

ORDER = ['show_video', 'edit_scene', 'add_scene', 'delete_scene', 'move_scene', 'change_template', 'set_length', 'rewrite_storyboard', 'set_colors', 'set_format', 'set_music', 'set_voice', 'set_transition', 'rename_project', 'review_video', 'export_video', 'web_search', 'read_page', 'save_fact', 'find_images', 'use_image', 'set_voiceover', 'illustrate_with_photos', 'make_film', 'set_look', 'add_clip', 'animate', 'custom_animation']
WEB_TOOLS = ("web_search", "read_page", "save_fact", "find_images", "use_image", "illustrate_with_photos", "make_film", "add_clip")


def build_tools(run: Run, catalog: list[dict], voices: list[str], web: bool = True) -> list:
    c = ToolContext(run, catalog, voices)
    found = {t.name: t for mod in (scenes, style, media, research, production, animation) for t in mod.tools(c)}
    return [found[n] for n in ORDER if web or n not in WEB_TOOLS]


__all__ = ["Run", "ToolContext", "build_tools", "WEB_TOOLS"]
