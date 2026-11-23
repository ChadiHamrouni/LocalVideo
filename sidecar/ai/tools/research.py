"""Web research: search, read pages, save facts into the brief."""

# No `from __future__ import annotations`: tool signatures use per-run Literal types that LangChain
# must resolve when it builds each tool's JSON Schema.
from typing import Annotated

from langchain_core.tools import tool

from ..context.facts import clip, prop_text
from ..core import node
from ..core.jobs import log, progress
from ..media import web
from .base import ToolContext


def tools(c: ToolContext) -> list:
    pid, run, names, voices = c.pid, c.run, c.names, c.voices
    scene_at, check_image, summary, _safe = c.scene_at, c.check_image, c.summary, c.safe
    Template, Transition = c.Template, c.Transition  # noqa: N806 (per-run Literal types)

    @tool
    @_safe
    def web_search(query: Annotated[str, "search words, including the product or topic name"]) -> str:
        """Search the web. Returns titles, links and short snippets."""
        if not node.settings()["assistant"]["webSearch"]:
            return "Error: web search is turned off in Settings."
        progress(f"Searching the web: {clip(query, 50)}", 0.3)
        rows = web.search(query, 5, node.settings()["assistant"].get("tavilyApiKey", ""))
        if not rows:
            return "No results. Try different search words."
        run.titles.update({r["url"]: r["title"] for r in rows})
        return "\n".join(f"[{i + 1}] {r['title']} ({web.domain(r['url'])})\n{r['url']}\n{clip(r['snippet'], 220)}" for i, r in enumerate(rows))

    @tool
    @_safe
    def read_page(url: Annotated[str, "a link from web_search"], focus: Annotated[str, "what you are looking for on the page"] = "") -> str:
        """Read the text of a web page (the passages most related to `focus`)."""
        if not node.settings()["assistant"]["webSearch"]:
            return "Error: web search is turned off in Settings."
        progress(f"Reading {web.domain(url)}", 0.4)
        text = web.read_page(url, focus)
        if not text:
            return "Error: no readable text on that page. Try another result."
        if url not in [s["url"] for s in run.sources]:
            run.sources.append({"url": url, "title": clip(run.titles.get(url) or web.domain(url), 80)})
            run.notes.append(text)
        return clip(text, 1800)

    @tool
    @_safe
    def save_fact(fact: Annotated[str, "one fact, stated exactly as the page says it"], source_url: Annotated[str, "the page it came from"]) -> str:
        """Add a web fact to the video's facts so scenes can use it. Only when the user wants it in the video, not for questions."""
        p = node.project(pid)
        entry = f"{fact.strip()[:150]} (source: {web.domain(source_url)})"
        if entry not in p["brief"]["features"]:
            node.patch_project(pid, brief={"features": [*p["brief"]["features"], entry]})
            run.done.append(f"Saved a fact from {web.domain(source_url)}")
        return f"Saved: {entry}"

    return [web_search, read_page, save_fact]
