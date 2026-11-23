"""Hierarchical director. Each step is a short, single-purpose, schema-constrained LangChain call:

  1. brief     (planner)  free text -> structured facts
  2. outline   (planner)  brief -> beats
  3. template  (router)   beat -> block id (enum of the few templates that fit)
  4. fill      (planner)  beat + block JSON Schema -> props + narration (one few-shot example)

Code, not the model, handles validation, timing and ordering. Results are committed through the Node
API, which re-voices the narration and recomputes durations.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from .. import prompts
from ..core import node
from ..context.facts import SPOKEN_WPS, WORDS_PER_SEC, asset_list, brief_text, claimed_numbers, clip, fmt_num, numbers_in, prop_text, word_count
from ..core.jobs import check_cancel, log, progress
from ..core.llm import structured

PURPOSES = ["hook", "problem", "reveal", "feature", "demo", "proof", "cta"]

SYSTEM = prompts.text("director")


# ---------------------------------------------------------------- 1. brief
class BriefOut(BaseModel):
    product: str = Field(min_length=1, max_length=40, description="the product's name exactly as written; if none is given, a 1-3 word descriptive name")
    description: str = Field(min_length=10, max_length=240, description="one or two sentences: what it is and who it is for")
    features: list[str] = Field(max_length=6, description="concrete facts or features stated in the text (each under 90 characters)")
    audience: str = Field(max_length=60, description="who it is for, or empty")
    tone: str = Field(max_length=40, description="tone of voice that fits, e.g. calm, confident, concise")


def brief_from_prompt(prompt: str) -> dict:
    """One free-text description -> a structured brief, using only what the user wrote."""
    return structured(
        "planner",
        task="brief",
        system="You turn a short description into a structured brief for a launch video. Use only facts from the text. Never invent numbers, URLs, customers or features. JSON only.",
        prompt=f'Description:\n"""{prompt[:2000]}"""',
        schema=BriefOut,
    )


# ---------------------------------------------------------------- 2. outline
def beat_bounds(duration: int) -> tuple[int, int]:
    lo = max(3, round(duration / 7))
    hi = max(lo + 1, min(14, round(duration / 4)))
    return lo, hi


def plan_outline(p: dict) -> list[dict]:
    lo, hi = beat_bounds(p["brief"]["durationSec"])
    schema = {
        "type": "object",
        "properties": {
            "beats": {
                "type": "array",
                "minItems": lo,
                "maxItems": hi,
                "items": {
                    "type": "object",
                    "properties": {
                        "purpose": {"type": "string", "enum": PURPOSES},
                        "message": {"type": "string", "minLength": 8, "maxLength": 140, "description": "the single point this beat makes, one sentence"},
                    },
                    "required": ["purpose", "message"],
                },
            }
        },
        "required": ["beats"],
    }

    def repair(v: dict) -> tuple[dict, list[str]]:
        beats = [b for i, b in enumerate(v["beats"]) if b["purpose"] != "cta" or i == len(v["beats"]) - 1]
        if beats and beats[0]["purpose"] == "cta":
            beats[0]["purpose"] = "hook"
        if not beats or beats[-1]["purpose"] != "cta":
            if len(beats) >= hi:
                beats.pop()
            beats.append({"purpose": "cta", "message": p["brief"].get("cta") or f"Try {p['brief']['product']} today."})
        return {"beats": beats}, []

    res = structured(
        "planner",
        task="outline",
        system=SYSTEM,
        schema=schema,
        check=repair,
        prompt=f"""{brief_text(p)}
{asset_list(p)}

Target length: {p['brief']['durationSec']} seconds. Write between {lo} and {hi} beats.
Rules:
- Beat 1 grabs attention (purpose "hook" or "problem").
- Then reveal the product, then one beat per key feature ("feature" or "demo"), optionally one "proof" beat.
- The last beat is the call to action (purpose "cta"), and only the last beat.
- Each message makes exactly one concrete point.""",
    )
    return res["beats"]


# ---------------------------------------------------------------- 3. template choice
def choose_block(p: dict, beat: dict, prev_block: str | None) -> str:
    options = [b for b in node.blocks() if beat["purpose"] in b["purposes"]]
    # Media templates only make sense when there is media to show.
    if not p["assets"]:
        options = [b for b in options if b["id"] != "app-demo"]
    # No numbers in the brief means nothing honest to count.
    if not numbers_in(brief_text(p)):
        others = [b for b in options if b["id"] != "stat-counter"]
        options = others or options
    if not any(a["kind"] == "image" for a in p["assets"]):
        others = [b for b in options if b["id"] != "screenshot-showcase"]
        options = others or options
    # The photo template needs a photo (one found on the web, or an upload the vision model called a photo).
    if not any(a["kind"] == "image" and (a.get("credit") or a.get("category") == "photo") for a in p["assets"]):
        options = [b for b in options if b["id"] != "photo"] or options
    if prev_block and len(options) > 1:
        options = [b for b in options if b["id"] != prev_block]
    if len(options) == 1:
        return options[0]["id"]
    if not options:
        return "statement"
    ids = [b["id"] for b in options]
    res = structured(
        "router",
        task=f"template:{beat['purpose']}",
        system="You pick the best visual template for one beat of a product video. Answer with JSON only.",
        schema={
            "type": "object",
            "properties": {"reason": {"type": "string", "maxLength": 120, "description": "one short reason"}, "block": {"type": "string", "enum": ids}},
            "required": ["reason", "block"],
        },
        prompt=f"Beat ({beat['purpose']}): {beat['message']}\n{asset_list(p)}\nTemplates:\n" + "\n".join(f"- {b['id']}: {b['description']}" for b in options),
    )
    return res["block"]


# ---------------------------------------------------------------- 4. fill
def _fill_prompt(*, product, pitch, facts, tone, index, total, purpose, message, block, words, assets, prev, notes="") -> str:
    return f"""Product: {product} - {pitch}
Facts you may use (nothing else): {facts}
{f"Research notes from the web (you may also use facts stated here): {notes}" if notes else ""}
Tone: {tone}
Beat {index + 1} of {total} ({purpose}): {message}
Template: {block['name']} - {block['description']}
{assets}
{f"""Fill "props" for the template and write "narration": the voice-over for this beat, {words}.
Narration should flow from the previous line and must not just read the on-screen text aloud.
Previous narration: {f'"{prev}"' if prev else "(none, this is the opening)"}""" if words else 'Fill "props" for the template. There is no voice-over: the on-screen words carry the story, so make them short, vivid and punchy.'}"""


def fill_scene(
    p: dict,
    beat: dict,
    block_id: str,
    index: int,
    total: int,
    prev_narration: str,
    *,
    instruction: str = "",
    current: dict | None = None,
    words: tuple[int, int] | None = None,
    notes: str = "",
    asset: str = "",
) -> dict:
    block = node.block(block_id)
    takes_asset = "asset" in block["schema"].get("properties", {})
    voiced = p["brief"].get("voiceover", True)
    d = p["brief"]["durationSec"]
    max_words = words[1] if words else max(8, round(d * WORDS_PER_SEC / total) + 4)
    # The target length is reached through the voice-over: each line gets a word *range* sized to its
    # share of the video (minus the pause after it). Explicit change requests skip the floor.
    share = max(6, round((d / total - 1.1) * SPOKEN_WPS))
    min_words = words[0] if words else (0 if instruction else max(4, round(share * (0.4 if beat["purpose"] == "cta" else 0.8))))
    word_rule = f"{min_words} to {max_words} words" if min_words else f"at most {max_words} words"

    ex = block["example"]
    example_prompt = _fill_prompt(
        product="LocalReel",
        pitch="a desktop studio where small local AI models write, voice and render launch videos",
        facts="runs on an 8 GB GPU; storyboard by Ollama models; voice-over checked by speech-to-text; renders HTML scenes to 1080p MP4",
        tone="calm, confident, concise",
        index=1,
        total=6,
        purpose=(block["purposes"] or ["feature"])[0],
        message=ex["message"],
        block=block,
        words="at most 22 words" if voiced else "",
        assets="",
        prev="Your product is ready. The launch video? Not yet.",
    )
    b = p["brief"]
    facts = "; ".join(x for x in [b["description"], *b["features"], b.get("cta") and f"call to action: {b['cta']}", b.get("url") and f"url: {b['url']}"] if x)
    prompt = _fill_prompt(
        product=b["product"], pitch=b["description"][:220], facts=facts, tone=b["tone"], index=index, total=total, purpose=beat["purpose"],
        message=beat["message"], block=block, words=word_rule if voiced else "", assets=asset_list(p), prev=prev_narration, notes=notes,
    )
    if current:
        prompt += f"\n\nCurrent version:\n{json.dumps(current, ensure_ascii=False)}"
    if instruction:
        prompt += f"\n\nChange request: {instruction}\nApply the change request and keep everything else that still works."
    if asset and takes_asset:
        a = next((x for x in p["assets"] if x["id"] == asset), None)
        prompt += f'\n\nUse asset "{asset}"' + (f" ({a['caption']})" if a and a.get("caption") else "") + ". Write the text so it fits what the image shows."

    allowed = set(claimed_numbers(brief_text(p))) | set(claimed_numbers(instruction)) | set(claimed_numbers(beat["message"])) | set(claimed_numbers(notes))
    known_stats = numbers_in(brief_text(p) + " " + notes)
    strict = bool(node.settings()["assistant"].get("strictFacts"))

    def check(v: dict) -> tuple[dict, list[str]]:
        if asset and takes_asset and isinstance(v.get("props"), dict):
            v["props"]["asset"] = asset  # the chosen image is a decision already made, not the model's
        r = node.check_props(p["id"], block_id, v["props"])
        props, errs = r["props"], list(r["errors"])
        narration = " ".join(v.get("narration", "").split()) if voiced else ""
        n = word_count(narration)
        if not voiced:
            pass
        elif n > max_words + 6:
            errs.append(f"narration has {n} words; use at most {max_words}")
        if voiced and min_words and n < min_words - 1:
            errs.append(f"narration has only {n} words; write {min_words} to {max_words} words so the video reaches {d} seconds")
        # Optional (Settings > strict facts): every figure shown or spoken must come from the facts or the request.
        made = [x for x in claimed_numbers(f"{prop_text(props)} {narration}") if x not in allowed] if strict else []
        if made:
            errs.append(f"these numbers are not in the facts: {', '.join(map(fmt_num, made))}. Remove them or use only numbers from the facts")
        if block_id == "stat-counter" and strict:
            for s in props.get("stats", []):
                if float(s.get("value", 0)) not in known_stats:
                    errs.append(f"{s.get('value')} is not a number from the brief; use only these numbers: {', '.join(map(fmt_num, sorted(known_stats))) or '(none)'}")
        return {"props": props, "narration": narration}, errs

    schema = (
        {"type": "object", "properties": {"props": block["schema"], "narration": {"type": "string", "minLength": 3, "maxLength": 300}}, "required": ["props", "narration"]}
        if voiced
        else {"type": "object", "properties": {"props": block["schema"]}, "required": ["props"]}
    )
    return structured(
        "planner",
        task=f"fill:{block_id}",
        system=SYSTEM,
        schema=schema,
        examples=[(example_prompt, {"props": ex["props"], "narration": ex["narration"]} if voiced else {"props": ex["props"]})],
        prompt=prompt,
        check=check,
    )


# ---------------------------------------------------------------- orchestration (commits through Node)
def _fallback_block(purpose: str) -> str:
    return "cta-outro" if purpose == "cta" else "statement" if purpose == "proof" else "kinetic-title"


def storyboard(pid: str) -> dict:
    p = node.patch_project(pid, clearScenes=True, status="planning")
    try:
        progress("outlining", 0.02)
        beats = plan_outline(p)
        log(f"outline: {' > '.join(b['purpose'] for b in beats)}", topic="plan")
        # Stage-batched: every router call first, then every planner call (no model swaps between them).
        block_ids: list[str] = []
        for i, beat in enumerate(beats):
            progress(f"choosing template {i + 1}/{len(beats)}", 0.05 + 0.15 * i / len(beats))
            block_ids.append(choose_block(p, beat, block_ids[-1] if block_ids else None))
        log(f"templates: {', '.join(block_ids)}", topic="plan")

        prev = ""
        for i, beat in enumerate(beats):
            progress(f"writing scene {i + 1}/{len(beats)}: {beat['purpose']}", 0.2 + 0.7 * i / len(beats))
            block_id = block_ids[i]
            try:
                f = fill_scene(p, beat, block_id, i, len(beats), prev)
            except Exception as e:
                check_cancel()
                # Graceful degradation: one stubborn scene never sinks the storyboard.
                block_id = _fallback_block(beat["purpose"])
                log(f"scene {i + 1}: {e} -> falling back to {block_id}", "warn", topic="plan")
                f = fill_scene(p, beat, block_id, i, len(beats), prev)
            hold = 0 if p["brief"].get("voiceover", True) else round(p["brief"]["durationSec"] / len(beats), 2)
            p = node.add_scene(pid, {"purpose": beat["purpose"], "message": beat["message"], "block": block_id, "props": f["props"], "narration": f["narration"], "voice": False, "hold": hold})
            prev = f["narration"]
        progress("recording the voice-over", 0.92)
        try:
            return node.voice(pid)
        except Exception as e:
            log(f"voice-over skipped: {e}", "warn", topic="voice")
            return node.patch_project(pid, status="ready")
    except Exception:
        node.patch_project(pid, status="ready")
        raise


def _scene_index(p: dict, sid: str) -> int:
    for i, s in enumerate(p["scenes"]):
        if s["id"] == sid:
            return i
    raise ValueError("scene not found")


def edit_scene(pid: str, sid: str, instruction: str, *, words: tuple[int, int] | None = None, notes: str = "") -> dict:
    p = node.project(pid)
    i = _scene_index(p, sid)
    s = p["scenes"][i]
    prev = p["scenes"][i - 1]["narration"] if i > 0 else ""
    f = fill_scene(p, s, s["block"], i, len(p["scenes"]), prev, instruction=instruction, current={"props": s["props"], "narration": s["narration"]}, words=words, notes=notes)
    return node.patch_scene(pid, sid, {"props": f["props"], "narration": f["narration"]})


def regenerate_scene(pid: str, sid: str, block_id: str | None = None, *, notes: str = "", asset: str = "", instruction: str = "") -> dict:
    p = node.project(pid)
    i = _scene_index(p, sid)
    s = p["scenes"][i]
    prev_block = p["scenes"][i - 1]["block"] if i > 0 else None
    block_id = block_id or choose_block(p, s, prev_block)
    prev = p["scenes"][i - 1]["narration"] if i > 0 else ""
    f = fill_scene(p, s, block_id, i, len(p["scenes"]), prev, notes=notes, asset=asset, instruction=instruction)
    return node.patch_scene(pid, sid, {"block": block_id, "props": f["props"], "narration": f["narration"]})


def add_scene(pid: str, at: int, block_id: str, about: str, *, notes: str = "", asset: str = "") -> dict:
    """Insert a new scene at 0-based position `at` (new content goes before a closing call to action)."""
    p = node.project(pid)
    n = len(p["scenes"])
    at = max(0, min(n, at))
    if block_id != "cta-outro" and at == n and n and p["scenes"][-1]["purpose"] == "cta":
        at = n - 1
    purpose = "cta" if block_id == "cta-outro" else "proof" if block_id == "stat-counter" else "feature"
    beat = {"purpose": purpose, "message": about}
    prev = p["scenes"][at - 1]["narration"] if at > 0 else ""
    f = fill_scene(p, beat, block_id, at, n + 1, prev, notes=notes, asset=asset)
    hold = 0 if p["brief"].get("voiceover", True) else round(p["brief"]["durationSec"] / (n + 1), 2)
    return node.add_scene(pid, {"at": at, "purpose": purpose, "message": about[:140] or "New scene", "block": block_id, "props": f["props"], "narration": f["narration"], "hold": hold})


def autofix_scene(pid: str, sid: str) -> dict:
    """Turn a scene's issues into a concrete change request."""
    p = node.project(pid)
    s = p["scenes"][_scene_index(p, sid)]
    visual = [i["message"] for i in s["issues"] if i["source"] != "audio" and i["severity"] != "info"]
    audio = [i["message"] for i in s["issues"] if i["source"] == "audio"]
    if not visual and not audio:
        return p
    asks = []
    if visual:
        asks.append(f"Fix these visual problems, usually by making on-screen text shorter: {' | '.join(visual)}")
    if audio:
        asks.append("Rephrase the narration with simpler words; spell product names the way they are pronounced.")
    return edit_scene(pid, sid, " ".join(asks))


def runtime(p: dict) -> float:
    return sum(s["duration"] for s in p["scenes"])


def fit_length(pid: str, secs: int) -> float:
    """Small models are poor at hitting a duration, so code measures the voiced result and spreads the
    deficit (or excess) over the voice-over lines with explicit word targets. One correction pass."""
    p = node.project(pid)
    if not p["brief"].get("voiceover", True):
        return retime(pid, secs)
    total = runtime(p)
    if abs(total - secs) <= secs * 0.1 or not p["scenes"]:
        return total
    longer = total < secs
    pool = [s for s in p["scenes"] if s["purpose"] != "cta" and not s.get("locked") and s["narration"]]
    if not pool:
        return total
    per_scene = (secs - total) / len(pool)
    for k, s in enumerate(pool):
        target = max(5, round(word_count(s["narration"]) + per_scene * SPOKEN_WPS))
        progress(f"fitting the length: scene {p['scenes'].index(s) + 1}", 0.5 + 0.4 * k / len(pool))
        how = (
            f"Make the voice-over longer: about {target} words. Keep the same point; add detail only from the facts given."
            if longer
            else f"Make the voice-over shorter: about {target} words. Keep the main point."
        )
        try:
            edit_scene(pid, s["id"], how, words=(max(4, target - 3), target + 3))
        except Exception as e:
            check_cancel()
            log(f"length fit skipped a scene: {e}", "warn")
    return runtime(node.project(pid))


def retime(pid: str, secs: int | None = None) -> float:
    """No voice-over: every scene gets an equal share of the target length (code, not the model, does timing)."""
    p = node.project(pid)
    secs = secs or p["brief"]["durationSec"]
    if p["scenes"]:
        share = round(secs / len(p["scenes"]), 2)
        for s in p["scenes"]:
            if abs(s.get("hold", 0) - share) > 0.01:
                node.patch_scene(pid, s["id"], {"hold": share})
    return runtime(node.project(pid))


def set_voiceover(pid: str, on: bool) -> dict:
    """Turn narration on (rewrites the storyboard with a voice-over) or off (clears it, times scenes by length)."""
    node.patch_project(pid, brief={"voiceover": on})
    if on:
        storyboard(pid)
        return {"runtime": fit_length(pid, node.project(pid)["brief"]["durationSec"])}
    p = node.project(pid)
    share = round(p["brief"]["durationSec"] / max(1, len(p["scenes"])), 2)
    for s in p["scenes"]:
        node.patch_scene(pid, s["id"], {"narration": "", "hold": share})
    return {"runtime": runtime(node.project(pid))}


def set_length(pid: str, secs: int) -> float:
    secs = max(10, min(180, int(secs)))
    node.patch_project(pid, brief={"durationSec": secs})
    storyboard(pid)
    return fit_length(pid, secs)

