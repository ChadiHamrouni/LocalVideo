"""The chat agent's tools, grouped by area. build_tools() assembles them for one run."""

from . import animation, production, scenes, style
from .helpers.base import ToolContext
from .run import Run

ORDER = ['show_video', 'edit_scene', 'add_scene', 'delete_scene', 'move_scene', 'change_template', 'change_picture', 'set_length', 'rewrite_storyboard', 'set_colors', 'set_format', 'set_music', 'set_voice', 'set_transition', 'rename_project', 'review_video', 'export_video', 'set_voiceover', 'make_film', 'set_look', 'find_animation', 'add_animation']


def build_tools(run: Run, catalog: list[dict], voices: list[str]) -> list:
    c = ToolContext(run, catalog, voices)
    found = {t.name: t for mod in (scenes, style, production, animation) for t in mod.tools(c)}
    return [found[n] for n in ORDER]

