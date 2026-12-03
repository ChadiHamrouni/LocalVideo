"""The chat assistant: a LangChain tool-calling agent (create_agent, LangGraph runtime) over the video.

The model sees the video's state, the recent conversation and typed tools (see
ai/tools). It calls tools, reads their results and decides the next step, within hard limits on model
and tool calls. Tools carry the deterministic guards and return plain-language results or errors.
"""

import re
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import (
    ModelCallLimitMiddleware,
    ToolCallLimitMiddleware,
    ToolErrorMiddleware,
    after_model,
    before_model,
    wrap_tool_call,
)
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, convert_to_messages, trim_messages

from .. import prompts
from ..context import templates
from ..context.helpers.text import clip
from ..context.video_state import video_state
from ..core import node
from ..core.jobs import Cancelled, check_cancel, log, progress
from ..core.helpers.messages import human_message, strip_think
from ..media.look import VideoLook
from ..models.project import Scene
from ..core.llm import chat_model
from ..tools import build_tools
from ..tools.run import Run

FRIENDLY = {
    "show_video": "Looking at the video", "edit_scene": "Rewriting a scene", "add_scene": "Adding a scene", "delete_scene": "Deleting a scene", "move_scene": "Moving a scene",
    "change_template": "Changing a template", "set_length": "Changing the length", "rewrite_storyboard": "Rewriting the storyboard",
    "set_colors": "Changing the colors", "set_format": "Changing the format", "set_music": "Adjusting the music", "set_voice": "Changing the voice",
    "set_transition": "Changing transitions", "rename_project": "Renaming", "review_video": "Reviewing", "export_video": "Exporting",
    "set_voiceover": "Changing the voice-over", "make_film": "Making the film", "set_look": "Changing the look",
    "find_animation": "Finding an animation", "add_animation": "Adding an animation", "change_picture": "Changing a picture",
}


HISTORY_TURNS = 8  # earlier messages the agent sees
MAX_LOOKS = 3  # looks per request: enough to see a change and its fix, never an endless loop
LOOK_INTRO = prompts.line("look_intro")


def _scene_key(s: Scene) -> str:
    import json

    # What a viewer sees: the template and its content. Not the duration: re-voicing after an edit changes it, and
    # counting that as a change made the agent look at the same scene twice.
    return json.dumps([s["block"], s["props"]], sort_keys=True)


def _history(messages: list[dict]) -> list[BaseMessage]:
    """The recent conversation (from a user turn), each message clipped."""
    msgs = convert_to_messages([(m["role"], clip(m["content"], 400)) for m in messages])
    return trim_messages(msgs, strategy="last", token_counter=len, max_tokens=HISTORY_TURNS, start_on="human")


def _tool_error(e: Exception, request: Any) -> str | None:
    """A failed tool call goes back to the model as text it can react to; a cancel stops the run."""
    if isinstance(e, Cancelled):
        return None
    log(f"tool {request.tool_call['name']} failed: {e}", "warn", topic="chat")
    return f"Error: {e}"


def chat(pid: str) -> dict:
    p = node.project(pid)
    s = node.settings()
    msgs = [m for m in p["chat"] if not m.get("pending")]
    if not msgs or msgs[-1]["role"] != "user":
        raise ValueError("no user message to answer")
    history = _history(msgs[:-1])

    run = Run(pid, msgs[-1]["content"])
    voices = node.voices().get("voices", [])
    tools = build_tools(run, templates.blocks(), voices)
    steps = 0

    @wrap_tool_call
    def one_at_a_time(request: Any, handler: Any) -> Any:
        """Tool calls run one at a time (several in one model turn would edit the same project), each reported."""
        nonlocal steps
        with run.lock:
            check_cancel()
            call = request.tool_call
            steps += 1
            log(f"tool: {call['name']} {call['args']}", topic="chat")
            progress(FRIENDLY.get(call["name"]) or call["name"], min(0.9, 0.15 + 0.06 * steps))
            return handler(request)

    @after_model
    def snapshot_scene_numbers(state: Any, runtime: Any) -> None:
        run.take_snapshot()
        return None

    # The agent SEES what it makes: whenever tools changed scenes, the next model call first gets a contact sheet of
    # those scenes (the whole video when many changed) and a verdict per scene from one vision call (media/look.py).
    seen_state = {s["id"]: _scene_key(s) for s in p["scenes"]}

    @before_model
    def look_at_changes(state: Any, runtime: Any) -> dict | None:
        nonlocal seen_state
        looked = sum(1 for m in state.get("messages", []) if isinstance(m, HumanMessage) and isinstance(m.content, list)
                     and any(isinstance(c, dict) and str(c.get("text", "")).startswith(LOOK_INTRO) for c in m.content))
        if looked >= MAX_LOOKS:
            return None
        now = node.project(pid)
        changed = [s["id"] for s in now["scenes"] if seen_state.get(s["id"]) != _scene_key(s)]
        seen_state = {s["id"]: _scene_key(s) for s in now["scenes"]}
        if not changed:
            return None
        progress("Looking at the result", 0.6)
        try:
            v = VideoLook(pid).look(None if len(changed) > 4 else changed, taste=False)
        except Exception as e:
            log(f"look failed: {e}", "warn", topic="look")
            return None
        if not v["image"]:
            return None
        return {"messages": [human_message(
            prompts.line("look_after_changes", intro=LOOK_INTRO, measured=v["text"]), [v["image"]])]}

    run.take_snapshot()
    agent = create_agent(
        chat_model("planner", s),
        tools,
        system_prompt=prompts.render("agent", state=video_state(p, s)) + (f"\nAvailable voices: {', '.join(voices)}." if voices else ""),
        middleware=[
            snapshot_scene_numbers,
            look_at_changes,
            one_at_a_time,
            ToolErrorMiddleware(on_error=_tool_error),
            ModelCallLimitMiddleware(run_limit=16, exit_behavior="end"),
            ToolCallLimitMiddleware(run_limit=24, exit_behavior="continue"),
        ],
    )

    progress("Thinking", 0.1)
    state: dict = {}
    for state in agent.stream({"messages": [*history, HumanMessage(msgs[-1]["content"])]}, {"recursion_limit": 120}, stream_mode="values"):
        check_cancel()

    final = next((m for m in reversed(state.get("messages", [])) if isinstance(m, AIMessage) and not m.tool_calls), None)
    reply = strip_think(str(final.content)) if final else ""
    if not reply or re.search(r"^\s*[{\[]|\w+\(\s*\d", reply):
        reply = ("Done: " + "; ".join(d[0].lower() + d[1:] for d in run.done) + ".") if run.done else "I couldn't work that out. Could you say it another way?"
    return {"reply": reply, "actions": run.done}
