"""The editing rules code enforces on the small model's shot list."""

from collections import Counter

from ai.agents import film

DESCS = [
    "hero tracking shot", "headlight detail", "badge close-up", "wheel and brake detail", "cockpit detail", "rolling shot at speed",
    "tail lights at night", "drone shot of a mountain road", "engine detail", "body line reflections", "low angle front", "gauge cluster",
]


def shot(**kw):
    base = {"act": "details", "kind": "photo", "photo": "hero tracking shot", "camera": "dolly-in", "text": "", "text_style": "none", "type_style": "slam", "transition": "cut", "beats": 2}
    return {**base, **kw}


def many(n, **kw):
    """n different photo shots (the repair drops repeats, so tests need distinct descriptions)."""
    return [shot(photo=f"{DESCS[i % len(DESCS)]} {i}", **kw) for i in range(n)]


def plan(shots, **kw):
    return {"look": "hype", "title": "SCORPION", "taglines": ["Unleashed.", "Born for speed."], "color": "red", "shots": shots, **kw}


def test_camera_quota_and_no_repeats():
    shots = [shot(photo=f"shot {i}", camera="crash-zoom" if i % 2 == 0 else "handheld") for i in range(22)]
    p, _ = film._repair(plan(shots), 6)
    body = p["shots"][:-1]
    cams = Counter(x["camera"] for x in body)
    assert max(cams.values()) <= -(-len(body) * 22 // 100)
    assert all(a["camera"] != b["camera"] for a, b in zip(body, body[1:]))


def test_flash_quota():
    shots = many(20, transition="flash")
    p, _ = film._repair(plan(shots), 6)
    assert sum(x["transition"] in ("flash", "glitch") for x in p["shots"][:-1]) <= 6


def test_none_text_is_cleared():
    p, _ = film._repair(plan(many(8, text="none", text_style="slam")), 6)
    assert all(x["text"] != "none" for x in p["shots"])


def test_type_shots_get_taglines_not_the_title():
    shots = many(6) + [shot(kind="type", text="SCORPION"), shot(kind="type", text="")]
    p, _ = film._repair(plan(shots), 6)
    mid_types = [x["text"] for x in p["shots"][:-1] if x["kind"] == "type"]
    assert "SCORPION" not in mid_types
    assert len(set(mid_types)) == len(mid_types)


def test_ends_on_the_title_card():
    p, _ = film._repair(plan(many(8)), 6)
    last = p["shots"][-1]
    assert last["kind"] == "type" and last["text"] == "SCORPION" and last["type_style"] == "title"


def test_title_never_appears_mid_film():
    # Variations the old exact-match check missed: a longer card, part of the title, words over footage.
    p = {**plan([]), "title": "LaFerrari Aperta"}
    p["shots"] = many(6) + [shot(kind="type", text="The LaFerrari Aperta"), shot(kind="type", text="Aperta"), shot(photo="side profile", text="LaFerrari Aperta", text_style="slam")]
    out, _ = film._repair(p, 6)
    assert all(not film._says_title(x["text"], "LaFerrari Aperta") for x in out["shots"][:-1])
    assert film._says_title(out["shots"][-1]["text"], "LaFerrari Aperta")
    assert not film._says_title("Open road", "LaFerrari Aperta")  # whole words only


def test_repeated_shot_list_is_collapsed():
    # The 4B model padded 22 shots by writing 10 and copying them.
    first = [shot(photo=DESCS[i], text=f"Line {i}" if i % 3 == 0 else "", text_style="slam" if i % 3 == 0 else "none") for i in range(10)]
    p, _ = film._repair(plan(first + [dict(x) for x in first]), 6)
    descs = [x["photo"] for x in p["shots"] if x["kind"] == "photo"]
    assert len(descs) == len(set(descs))
    texts = [x["text"] for x in p["shots"] if x["text"]]
    assert len(texts) == len(set(texts))


def test_stray_suffix_is_stripped():
    p, _ = film._repair(plan([shot(photo="headlight detail, macro, d6")] + many(6)), 6)
    assert p["shots"][0]["photo"] == "headlight detail, macro"


def test_acts_are_in_story_order_and_drive_exists():
    shots = [shot(photo="a", act="hero"), shot(photo="b", act="details"), shot(photo="c", act="tease"), shot(photo="d", act="details")]
    p, _ = film._repair(plan(shots), 4)
    acts = [x["act"] for x in p["shots"][:-1]]
    order = [film.ACTS.index(a) for a in acts]
    assert order == sorted(order)
    assert "drive" in acts  # added when the model wrote no moving shots


def test_fade_black_only_between_acts():
    shots = [shot(photo="a", act="tease"), shot(photo="b", act="tease", transition="fade-black"), shot(photo="c", act="details", transition="fade-black"),
             shot(photo="d", act="drive"), shot(photo="e", act="hero")]
    p, _ = film._repair(plan(shots), 4)
    for a, b in zip(p["shots"], p["shots"][1:]):
        if b["transition"] == "fade-black":
            assert a["act"] != b["act"]


def test_short_narration_is_sent_back():
    _, errs = film._repair(plan(many(8), voiceover=["Silence.", "The engine wakes up now.", "SCORPION."]), 6)
    assert any("6 to 14 words" in e for e in errs)


def test_opens_on_footage_not_a_text_card():
    shots = [shot(kind="type", text="Silence before the scream.", act="tease")] + many(7)
    p, _ = film._repair(plan(shots), 6)
    assert p["shots"][0]["kind"] == "photo"


def test_expand_cuts_shots_without_repeating_text():
    p, _ = film._repair(plan([shot(photo=DESCS[i], act=film.ACTS[min(3, i // 2)], text="Born." if i == 2 else "", text_style="slam" if i == 2 else "none") for i in range(8)]), 6)
    cuts = film._expand(p["shots"], 21)
    assert 19 <= len(cuts) <= 21
    assert cuts[-1]["type_style"] == "title" and cuts[0]["part"] == 0
    per = Counter(c["group"] for c in cuts)
    assert max(per.values()) <= 3
    assert all(c["text"] == "" and c["transition"] == "cut" for c in cuts if c["part"] > 0)
    assert all(a["camera"] != b["camera"] for a, b in zip(cuts, cuts[1:]) if a["group"] == b["group"])


def test_allocate_beats_holds_title_and_starts_drive_on_the_lift():
    shots = [shot(photo=f"t{i}", act="tease") for i in range(2)] + [shot(photo=f"d{i}", act="details") for i in range(4)] + \
            [shot(photo=f"v{i}", act="drive") for i in range(6)] + [shot(photo="h", act="hero"), shot(kind="type", text="X", act="hero")]
    energy = [-30.0] * 24 + [-12.0] * 26  # the track lifts at beat 24
    beat = 0.64
    lift = film._allocate_beats(shots, 50, beat, "And now, the world is ready for it.", energy)
    assert sum(x["beats"] for x in shots) == 50
    assert shots[-1]["beats"] * beat >= 8 / 2.3 + 2.5  # line + ~2.5 s hold
    assert lift == 24 and sum(x["beats"] for x in shots[:6]) == 24


def test_fit_beats_hits_target_exactly():
    shots = [shot(beats=b) for b in (1, 2, 3, 8, 2, 2)]
    film._fit_beats(shots, 40)
    assert sum(x["beats"] for x in shots) == 40 and all(x["beats"] >= 1 for x in shots)


def test_short_queries_keep_brand_and_key_nouns():
    assert film._short_queries("car interior steering wheel", "Ferrari")[0] == "Ferrari steering wheel"
    assert film._short_queries("anything", "Ferrari")[-1] == "Ferrari"
