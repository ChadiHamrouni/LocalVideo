"""Media: openly licensed photos, footage clips, photo-illustrating every scene."""

# No `from __future__ import annotations`: tool signatures use per-run Literal types that LangChain
# must resolve when it builds each tool's JSON Schema.
import re
from typing import Annotated, Literal

from langchain_core.tools import tool

from ..agents import director
from ..context.facts import clip, prop_text
from ..core import node
from ..core.jobs import log, progress
from ..core.llm import structured
from ..media import footage
from ..media import vision
from ..media import web
from .base import ToolContext


def tools(c: ToolContext) -> list:
    pid, run, names, voices = c.pid, c.run, c.names, c.voices
    scene_at, check_image, summary, _safe = c.scene_at, c.check_image, c.summary, c.safe
    Template, Transition = c.Template, c.Transition  # noqa: N806 (per-run Literal types)

    @tool
    @_safe
    def find_images(query: Annotated[str, "what the photo should show, in a few plain words (e.g. 'podcast microphone')"]) -> str:
        """Find openly licensed photos (free for commercial use and editing) to use in the video. Returns numbered candidates that passed a visual check."""
        if not node.settings()["assistant"]["webSearch"]:
            return "Error: web search is turned off in Settings."
        progress(f"Finding photos: {clip(query, 40)}", 0.3)
        p = node.project(pid)
        # Orientation follows the video, not the model (a square photo in a landscape video crops badly).
        aspect = {"16:9": "landscape", "9:16": "portrait", "1:1": "square"}[p["aspect"]]
        rows = web.find_images(query, 6, aspect)
        if len(rows) < 3:
            rows += [r for r in web.find_images(query, 6) if r["url"] not in {x["url"] for x in rows}]
        if not rows:
            return "No openly licensed photos found. Try simpler or more general words."
        # Titles on photo sites are often meaningless, and results include cartoons and branded images,
        # so the vision model checks each candidate; only real, on-topic photos without logos are offered.
        good: list[dict] = []
        rejected: list[str] = []
        for k, r in enumerate(rows[:6]):
            if len(good) >= 3:
                break
            progress(f"Checking photo {k + 1}", 0.35 + 0.08 * k)
            try:
                v = vision.judge_photo(web.thumbnail_b64(r["thumbnail"]), query)
            except Exception as e:
                log(f"photo check failed: {e}", "warn", topic="chat")
                continue
            why = [w for w, bad in (("not a real photo", not v["real_photo"]), ("off-topic", not v["matches_request"]), ("has text or logos", v["text_or_logos"])) if bad]
            if why:
                rejected.append(f"{clip(v['shows'], 60)} ({', '.join(why)})")
                continue
            good.append({**r, "seen": v["shows"]})
        run.images = good
        if not good:
            return "No suitable photo found (" + "; ".join(rejected[:4]) + "). Try different, more general words."
        return "\n".join(f"[{i + 1}] shows: {r['seen']} | {r['license']}" for i, r in enumerate(good))

    @tool
    @_safe
    def use_image(number: Annotated[int, "candidate number from find_images"]) -> str:
        """Download one photo from find_images into the project. Returns its asset id for add_scene or change_template."""
        if not run.images:
            return "Error: call find_images first."
        if not 1 <= number <= len(run.images):
            return f"Error: pick a number from 1 to {len(run.images)}."
        c = run.images[number - 1]
        progress("Downloading the photo", 0.5)
        r = node.import_image(pid, c["url"], c["credit"], c["source"], c["license"])
        if (r.get("width") or 0) < 640:
            node.delete(f"/api/projects/{pid}/assets/{r['assetId']}")
            return f"Error: that photo is only {r.get('width')} px wide, too small for video. Pick another candidate."
        cap = vision.describe(r["vision"], node.project(pid)["brief"]["product"])
        node.patch_asset(pid, r["assetId"], caption=cap["caption"], category=cap["category"])
        run.done.append(f"Added a {c['license']} photo from {c['provider'] or web.domain(c['source'])}")
        run.sources.append({"url": c["source"], "title": clip(c["credit"], 80)})
        return f"Imported as asset {r['assetId']} ({r['width']}x{r['height']} px): {cap['caption']}. Its credit is shown on screen automatically: {c['credit']}"

    @tool
    @_safe
    def illustrate_with_photos(
        subject: Annotated[str, "what the photos are of: the product or topic name, e.g. 'Ferrari sports car'"],
        scenes: Annotated[str, "scene numbers like '1,3,4', or 'all'"] = "all",
        camera: Literal["calm", "dynamic"] = "calm",
    ) -> str:
        """Give scenes real photos: finds a fitting, openly licensed photo for each scene (checked by the vision model), switches it to the Photo template and adds the credit. camera=dynamic uses energetic camera moves."""
        if not node.settings()["assistant"]["webSearch"]:
            return "Error: web search is turned off in Settings."
        p = node.project(pid)
        if scenes.strip().lower() in ("", "all"):
            targets = [s for s in p["scenes"] if s["purpose"] != "cta"]
        else:
            targets = [scene_at(int(x))[1] for x in re.findall(r"\d+", scenes)]
        if not targets:
            return "Error: no scenes to illustrate."
        number = {s["id"]: i + 1 for i, s in enumerate(p["scenes"])}
        progress("Planning photos", 0.1)
        plan = structured(
            "planner",
            task="photo-queries",
            system="You plan photos for a video. Each query is 2-4 plain words, general enough to find on a free photo site. JSON only.",
            prompt=f"Subject: {subject}\nWrite one photo search query per scene, each showing a different view that fits the scene:\n"
            + "\n".join(f"{k + 1}. {s['message']} | on screen: {clip(prop_text(s['props']), 80)}" for k, s in enumerate(targets)),
            schema={"type": "object", "properties": {"queries": {"type": "array", "minItems": len(targets), "maxItems": len(targets), "items": {"type": "string", "maxLength": 60}}}, "required": ["queries"]},
        )["queries"]
        aspect = {"16:9": "landscape", "9:16": "portrait", "1:1": "square"}[p["aspect"]]
        used = {a.get("source") for a in p["assets"]}
        moves = ["rush-in", "orbit", "tilt-up", "pan-left", "rush-in", "pan-right", "orbit", "tilt-up"]
        report: list[str] = []
        for k, s in enumerate(targets):
            n = number[s["id"]]
            progress(f"Photo for scene {n} ({k + 1}/{len(targets)}): {clip(plan[k], 40)}", 0.15 + 0.8 * k / len(targets))
            pick = None
            for q in dict.fromkeys([plan[k], f"{subject} {plan[k].split()[-1]}", subject]):
                try:
                    cands = web.find_images(q, 6, aspect) or web.find_images(q, 6)
                except Exception as e:
                    log(f"photo search failed: {e}", "warn", topic="chat")
                    continue
                for c in cands:
                    if c["source"] in used:
                        continue
                    try:
                        v = vision.judge_photo(web.thumbnail_b64(c["thumbnail"]), q)
                    except Exception:
                        continue
                    if v["real_photo"] and v["matches_request"] and not v["text_or_logos"]:
                        pick = c
                        break
                if pick:
                    break
            if not pick:
                report.append(f"scene {n}: no suitable photo found")
                continue
            try:
                r = node.import_image(pid, pick["url"], pick["credit"], pick["source"], pick["license"])
                cap = vision.describe(r["vision"], subject)
                node.patch_asset(pid, r["assetId"], caption=cap["caption"], category="photo")
                used.add(pick["source"])
                ask = f"Use the {moves[k % len(moves)]} camera move." if camera == "dynamic" else ""
                director.regenerate_scene(pid, s["id"], "photo", notes=run.notes_text(), asset=r["assetId"], instruction=ask)
                if camera == "dynamic":  # the cut list's rhythm is decided in code, not left to the model
                    cur = next(x for x in node.project(pid)["scenes"] if x["id"] == s["id"])
                    node.patch_scene(pid, s["id"], {"props": {**cur["props"], "motion": moves[k % len(moves)]}})
                run.sources.append({"url": pick["source"], "title": clip(pick["credit"], 80)})
                report.append(f"scene {n}: {clip(cap['caption'], 80)} ({pick['license']})")
            except Exception as e:
                report.append(f"scene {n}: failed ({clip(str(e), 80)})")
        ok = sum(1 for x in report if "(" in x and "failed" not in x and "no suitable" not in x)
        run.done.append(f"Added photos to {ok} of {len(targets)} scenes")
        return f"Photos added to {ok} of {len(targets)} scenes:\n- " + "\n- ".join(report)

    @tool
    @_safe
    def add_clip(
        about: Annotated[str, "what the footage should show, e.g. 'Ferrari driving on a mountain road'"],
        after: Annotated[int, "scene number it goes after (0 = at the start)"],
        camera: Literal["dolly-in", "dolly-out", "crash-zoom", "whip-in", "orbit", "dutch", "handheld", "rack-focus", "truck-left", "truck-right", "crane-up", "speed-ramp", "push-through"] = "dolly-in",
        text: Annotated[str, "on-screen words, or empty"] = "",
        seconds: Annotated[float, "how long the shot lasts"] = 3.0,
    ) -> str:
        """Add a video clip shot: finds footage on YouTube, downloads a short low-resolution section and adds it as a new shot."""
        a = node.settings()["assistant"]
        if not a.get("videoClips", True):
            return "Error: video clips are turned off in Settings."
        progress(f"Finding footage: {clip(about, 40)}", 0.3)
        windows, temps = footage.gather(about, [about], 3, int(a.get("clipHeight", 480)), people_ok=bool(re.search(r"\b(people|person|driver|man|woman|hands?)\b", about, re.I)))
        try:
            (w,) = footage.final_check(footage.match(windows, [about], about), about) if windows else (None,)
            if w:
                footage.import_chosen(pid, [w])
        finally:
            footage.cleanup(temps)
        if not w or not w.asset:
            return "No suitable footage found (every candidate failed the visual checks). Try different words."
        aid = w.asset
        p = node.project(pid)
        at = max(0, min(len(p["scenes"]), after))
        node.add_scene(pid, {
            "at": at, "purpose": "feature", "message": about[:140], "block": "shot",
            "props": {"asset": aid, "camera": camera, "text": text, "textStyle": "slam" if text else "none", "focus": "center", "start": round(w.offset, 2), "speed": "normal"},
            "narration": "", "voice": False, "hold": max(0.8, min(12.0, seconds)),
        })
        run.done.append(f"Added a video clip shot (scene {at + 1})")
        return f"Added scene {at + 1}: footage of {about} with a {camera} move."

    return [find_images, use_image, illustrate_with_photos, add_clip]
