"""Prompts load from their files, the chat history is trimmed, and the agent's tools are well-formed."""

from ai import prompts
from ai.agents.chat import _history
from ai.tools import build_tools
from ai.tools.run import Run

CATALOG = [{"id": "shot", "name": "Cinematic shot"}, {"id": "photo", "name": "Photo"}, {"id": "statement", "name": "Big statement"}]


def test_every_prompt_file_loads():
    for name in ("agent", "director", "film_director", "film_shots"):
        assert len(prompts.text(name)) > 40
    assert "{state}" not in prompts.render("agent", state="VIDEO STATE")
    assert "VIDEO STATE" in prompts.render("agent", state="VIDEO STATE")


def test_looks_have_style_and_music():
    looks = prompts.looks()
    assert {"clean", "cinematic", "hype", "noir", "dreamy", "retro", "editorial"} <= set(looks)
    assert all(v.style and v.music and v.transitions and v.film.cut_sec for v in looks.values())


def test_history_keeps_roles_and_recent_turns():
    msgs = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i} " + "x" * 600} for i in range(12)]
    h = _history(msgs)
    assert len(h) <= 8 and type(h[0]).__name__ == "HumanMessage" and type(h[1]).__name__ == "AIMessage"
    assert h[-1].content.startswith("m11") and len(h[-1].content) <= 400


def test_tools_are_typed_and_described():
    tools = build_tools(Run("p1"), CATALOG, ["jean"])
    assert len(tools) == 22
    for t in tools:
        assert t.description, t.name
        assert t.tool_call_schema.model_json_schema()["type"] == "object"
    add = next(t for t in tools if t.name == "add_scene").tool_call_schema.model_json_schema()
    assert add["properties"]["template"]["enum"] == [b["id"] for b in CATALOG]


def test_a_scene_is_changed_at_most_twice_per_request(monkeypatch):
    from ai.tools.scope import RequestScope

    scope = RequestScope("", ["s1", "s2"])
    assert scope.edit_allowed("s1", 3) == "" and scope.edit_allowed("s1", 3) == ""
    stop = scope.edit_allowed("s1", 3)
    assert "already changed 2 times" in stop and "different kind of fix" in stop
    assert scope.edit_allowed("s2", 4) == ""  # other scenes are unaffected
