"""Text formatting for tool replies."""

import json

from ...context.helpers.text import clip


def animation_line(item: dict) -> str:
    """One compact line per item: name, what it does, length, and its variables with defaults."""
    vs = []
    for v in item["variables"]:
        opt = f" one of {'/'.join(map(str, v['options']))}" if v.get("options") else ""
        vs.append(f"{v['id']} ({v['type']}{opt}, e.g. {json.dumps(v.get('default'))[:40]})")
    return f"- {item['name']}: {clip(item['description'], 140)} [{item['seconds']}s] values: {'; '.join(vs) or 'none'}"
