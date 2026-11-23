"""Editable memory for the assistant and the film director.

- notes/*.md   plain-language notes (brand voice, style rules, do's and don'ts). Lines starting with
               "<!--" or "#" are comments; everything else is added to the prompts. Edit freely.
- history()    the recent conversation, trimmed, as LangChain messages.
"""

from __future__ import annotations

from pathlib import Path

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from ..context.facts import clip

NOTES = Path(__file__).parent / "notes"
HISTORY_TURNS = 8


def notes() -> str:
    out = []
    for f in sorted(NOTES.glob("*.md")):
        body = "\n".join(l for l in f.read_text(encoding="utf-8").splitlines() if l.strip() and not l.lstrip().startswith(("#", "<!--")))
        if body.strip():
            out.append(f"{f.stem}:\n{body.strip()}")
    return "\n\n".join(out)


def notes_block() -> str:
    """Memory notes as a prompt section, or "" when there are none."""
    n = notes()
    return f"\n\nNotes to follow (from memory):\n{n}" if n else ""


def history(messages: list[dict], turns: int = HISTORY_TURNS) -> list[BaseMessage]:
    """The last turns of the conversation (sources lists dropped, long messages clipped)."""
    out: list[BaseMessage] = []
    for m in messages[-turns:]:
        content = clip(m["content"].split("\n\nSources:")[0], 400)
        out.append(HumanMessage(content) if m["role"] == "user" else AIMessage(content))
    return out
