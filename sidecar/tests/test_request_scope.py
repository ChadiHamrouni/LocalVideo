"""A request about named scenes changes only those scenes (no model, no Node: the rule is plain code).
Seen: "Scene 1: show my logo above the headline" ended with scene 1 rebuilt as an animation and four new scenes."""
from ai.tools.scope import RequestScope


def _run(text: str, n: int = 6) -> RequestScope:
    return RequestScope(text, [f"s{i}" for i in range(1, n + 1)])


def test_names_scenes_in_the_message():
    assert _run("Scene 1: show my logo").named() == [1]
    assert _run("make scenes 2 and 4 shorter").named() == [2, 4]
    assert _run("make the opening punchier").named() == []


def test_only_named_scenes_change():
    r = _run("Scene 1: show my logo above the headline")
    assert r.in_scope("s1") == ""
    assert r.in_scope("s3").startswith("Not done")
    assert r.edit_allowed("s3", 3).startswith("Not done")


def test_no_scene_named_means_no_limit():
    r = _run("make the video 60 seconds long")
    assert r.in_scope("s3") == "" and r.whole_video_allowed() == "" and r.add_allowed(0) == ""


def test_adding_needs_an_add_request_next_to_a_named_scene():
    assert _run("Scene 1: show my logo").add_allowed(0).startswith("Not done")
    assert _run("add a diagram showing how it works after scene 2").add_allowed(2) == ""
    assert _run("add a diagram after scene 2").add_allowed(5).startswith("Not done")


def test_whole_video_changes_wait_for_a_whole_video_request():
    assert _run("Scene 2: make it shorter").whole_video_allowed().startswith("Not done")


def test_delete_needs_a_delete_request():
    assert _run("Delete scene 3.").delete_allowed("s3") == ""
    assert _run("Scene 3: switch it to the call to action template").delete_allowed("s3").startswith("Not done")


def test_quoted_words_are_collected():
    r = _run('Scene 9: change only its caption to "Every line checked by speech recognition".')
    assert r.quoted() == ["Every line checked by speech recognition"]
    assert _run("make scene 2 punchier").quoted() == []
