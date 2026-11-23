"""Prompts load from their files, memory notes reach the prompts, and the agent's tools are well-formed."""

from ai import memory, prompts
from ai.tools import WEB_TOOLS, Run, build_tools

CATALOG = [{"id": "shot", "name": "Cinematic shot"}, {"id": "photo", "name": "Photo"}, {"id": "statement", "name": "Big statement"}]


def test_every_prompt_file_loads():
    for name in ("agent", "director", "film_director", "film_shots"):
        assert len(prompts.text(name)) > 40
    assert "{state}" not in prompts.render("agent", state="VIDEO STATE")
    assert "VIDEO STATE" in prompts.render("agent", state="VIDEO STATE")


def test_looks_have_style_and_music():
    looks = prompts.looks()
    assert {"clean", "cinematic", "hype", "noir", "dreamy", "retro", "editorial"} <= set(looks)
    assert all(v["style"] and v["music"] for v in looks.values())


def test_memory_notes_ignore_comments(tmp_path, monkeypatch):
    (tmp_path / "brand.md").write_text("# Brand\n<!-- comment -->\nAlways call it SCORPION.\n", encoding="utf-8")
    (tmp_path / "empty.md").write_text("# Nothing here\n", encoding="utf-8")
    monkeypatch.setattr(memory, "NOTES", tmp_path)
    assert memory.notes() == "brand:\nAlways call it SCORPION."
    assert "Always call it SCORPION." in memory.notes_block()


def test_history_drops_sources_and_keeps_roles():
    msgs = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "answer\n\nSources:\n[1] x"}]
    h = memory.history(msgs)
    assert [type(m).__name__ for m in h] == ["HumanMessage", "AIMessage"]
    assert h[1].content == "answer"


def test_tools_are_typed_and_described():
    tools = build_tools(Run("p1"), CATALOG, ["jean"])
    assert len(tools) == 28
    anim = next(t for t in tools if t.name == "animate").tool_call_schema.model_json_schema()
    assert anim["properties"]["kind"]["enum"] == ["title", "counter", "equation", "chart", "graph"]
    for t in tools:
        assert t.description, t.name
        assert t.tool_call_schema.model_json_schema()["type"] == "object"
    add = next(t for t in tools if t.name == "add_scene").tool_call_schema.model_json_schema()
    assert add["properties"]["template"]["enum"] == [b["id"] for b in CATALOG]


def test_web_tools_can_be_turned_off():
    names = {t.name for t in build_tools(Run("p1"), CATALOG, [], web=False)}
    assert not names & set(WEB_TOOLS)
