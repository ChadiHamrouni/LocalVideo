"""How the brief is told to the models: the product facts and the uploaded visuals as prompt text."""

from __future__ import annotations
from ..models.project import Brief, Project

WORDS_PER_SEC = 2.5
# Measured speaking rate of the TTS voices (words per second of audio), used to size lines for a target length.
SPOKEN_WPS = 2.75


def brief_text(p: Project) -> str:
    b = p["brief"]
    lines = [
        f"Subject: {b['product']}",
        f"What it is: {b['description']}",
        ("Key features:\n" + "\n".join(f"- {f}" for f in b["features"])) if b["features"] else "",
        f"Audience: {b['audience']}",
        f"Tone: {b['tone']}",
        f"Direction: {b['direction']}" if b.get("direction") else "",
        f"Call to action: {b['cta']}" if b.get("cta") else "",
        f"URL: {b['url']}" if b.get("url") else "",
        # The user's own words carry every fact (the extracted list above is a summary and can't hold a long request).
        f'The user\'s request (the source of every fact):\n"""{b["request"]}"""' if b.get("request") else "",
    ]
    return "\n".join(x for x in lines if x)


def asset_list(p: Project) -> str:
    if not p["assets"]:
        return ""
    return "Uploaded visuals:\n" + "\n".join(f"- {a['id']}: {a.get('category') or a['kind']} - {a.get('caption') or '(not described yet)'}" for a in p["assets"])


def brief_facts(b: Brief) -> str:
    """Every fact a scene may use: the brief's, then the user's own request."""
    facts = "; ".join(x for x in [b["description"], *b["features"], b.get("cta") and f"call to action: {b['cta']}", b.get("url") and f"url: {b['url']}"] if x)
    if b.get("request"):
        facts += f'\nThe user\'s request, with every fact you may use:\n"""{b["request"]}"""'
    return facts
