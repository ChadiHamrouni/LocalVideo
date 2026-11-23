"""The chat assistant: a LangChain tool-calling agent (create_agent, LangGraph runtime) over the video.

The model sees the video's state, editable memory notes, the recent conversation and typed tools (see
ai/tools). It calls tools, reads their results and decides the next step, within hard limits on model
and tool calls. Tools carry the deterministic guards and return plain-language results or errors.
"""

import re
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware, after_model
from langchain_core.messages import AIMessage, HumanMessage

from .. import memory, prompts
from ..context.video_state import video_state
from ..core import node
from ..core.jobs import check_cancel, log, progress
from ..core.llm import chat_model, strip_think
from ..tools import Run, build_tools

FRIENDLY = {
    "show_video": "Looking at the video", "edit_scene": "Rewriting a scene", "add_scene": "Adding a scene", "delete_scene": "Deleting a scene", "move_scene": "Moving a scene",
    "change_template": "Changing a template", "set_length": "Changing the length", "rewrite_storyboard": "Rewriting the storyboard",
    "set_colors": "Changing the colors", "set_format": "Changing the format", "set_music": "Adjusting the music", "set_voice": "Changing the voice",
    "set_transition": "Changing transitions", "rename_project": "Renaming", "review_video": "Reviewing", "export_video": "Exporting",
    "web_search": "Searching the web", "read_page": "Reading a page", "save_fact": "Saving a fact",
    "find_images": "Finding photos", "use_image": "Adding a photo", "set_voiceover": "Changing the voice-over", "illustrate_with_photos": "Adding photos", "make_film": "Making the film", "set_look": "Changing the look", "add_clip": "Adding footage",
}


def chat(pid: str) -> dict:
    p = node.project(pid)
    s = node.settings()
    msgs = [m for m in p["chat"] if not m.get("pending")]
    if not msgs or msgs[-1]["role"] != "user":
        raise ValueError("no user message to answer")
    history = memory.history(msgs[:-1])

    run = Run(pid)
    run.user_text = msgs[-1]["content"]
    voices = node.voices().get("voices", [])
    tools = build_tools(run, node.blocks(), voices, web=bool(s["assistant"]["webSearch"]))
    @after_model
    def snapshot_scene_numbers(state: Any, runtime: Any) -> None:
        run.take_snapshot()
        return None

    run.take_snapshot()
    agent = create_agent(
        chat_model("planner", s),
        tools,
        system_prompt=prompts.render("agent", state=video_state(p, s)) + (f"\nAvailable voices: {', '.join(voices)}." if voices else "") + memory.notes_block(),
        middleware=[
            snapshot_scene_numbers,
            ModelCallLimitMiddleware(run_limit=16, exit_behavior="end"),
            ToolCallLimitMiddleware(run_limit=24, exit_behavior="continue"),
        ],
    )

    progress("Thinking", 0.1)
    state: dict = {}
    step = 0
    seen: set = set()
    for state in agent.stream({"messages": [*history, HumanMessage(msgs[-1]["content"])]}, {"recursion_limit": 120}, stream_mode="values"):
        check_cancel()
        last = state["messages"][-1]
        if isinstance(last, AIMessage) and last.tool_calls and (last.id or id(last)) not in seen:
            seen.add(last.id or id(last))
            step += 1
            calls = ", ".join(FRIENDLY.get(c["name"], c["name"]) for c in last.tool_calls)
            log(f"tools: {[(c['name'], c['args']) for c in last.tool_calls]}", topic="chat")
            progress(calls, min(0.9, 0.15 + 0.12 * step))

    final = next((m for m in reversed(state.get("messages", [])) if isinstance(m, AIMessage) and not m.tool_calls), None)
    reply = strip_think(str(final.content)) if final else ""
    if not reply or re.search(r"^\s*[{\[]|\w+\(\s*\d", reply):
        reply = ("Done: " + "; ".join(d[0].lower() + d[1:] for d in run.done) + ".") if run.done else "I couldn't work that out. Could you say it another way?"
    if run.sources:
        reply += "\n\nSources:\n" + "\n".join(f"[{i + 1}] [{s_['title']}]({s_['url']})" for i, s_ in enumerate(run.sources))
    return {"reply": reply, "actions": run.done}
