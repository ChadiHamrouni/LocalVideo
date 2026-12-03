"""The agent's eyes: a contact sheet of the video (one still per scene, numbered) and one vision call that says,
scene by scene, what looks wrong and how to fix it. Measurements (OCR, CLIP, pixels: media/review.py) stay the
source of truth for precise faults; looking adds what they cannot judge: a scene that is dull, too dark, cluttered,
off the video's message, or that repeats another. One call per look at the whole video, never one per scene.

Stills come from Node (render/stills.ts: the real runtime, no video render) or from frames a review already sampled."""

from __future__ import annotations

from .. import prompts
from ..context.helpers.text import clip, prop_text
from ..core import node
from ..core.jobs import log
from ..core.llm import structured
from ..models.project import Scene
from .helpers.images import contact_sheet, load_image
from .helpers.quality import EMPTY, SIMILAR, detail

# Judged by code, not by the model: a repeat (CLIP similarity of two stills, any two scenes) and an empty frame
# (edge density). A 4B model asked to find repeats on an 18-tile sheet missed three copies of one screenshot.
MEASURED = ("repeat", "empty")


# Two scenes showing DIFFERENT sources (two screens of one app, two photos) are a repeat only when nearly identical:
# CLIP put different dark screens of the same app above 0.84 (10 of 16 flagged, 3 real). The same source keeps 0.84.
SIMILAR_OTHER_SOURCE = 0.93


class VideoLook:
    """A look at one project's video: its stills on a contact sheet, what code measures on them, one vision verdict."""

    def __init__(self, pid: str):
        self.pid = pid

    @staticmethod
    def _scene_line(n: int, s: Scene) -> str:
        frame = s["props"].get("frame")
        kind = s["block"] + (f"/{frame}" if frame and frame != "full" else "") + (f" ({s['props'].get('item')})" if s["block"] == "hf" else "")
        words = clip(prop_text(s["props"]), 90)
        return f"{n}. {kind}: {clip(s['message'], 80)} | on screen: {words or '(no words)'}"

    @staticmethod
    def _measured(shown: list[int], images: list, sources: list[str] | None = None) -> list[dict]:
        """Repeats and empty frames, from the stills themselves."""
        from . import see

        out: list[dict] = []
        feats = see.embed_images(images)
        first_of: dict[int, int] = {}
        for b in range(len(shown)):
            for a in range(b):
                sim = float(feats[a] @ feats[b])
                same = bool(sources and sources[a] and sources[a] == sources[b])
                if sim > (SIMILAR if same else SIMILAR_OTHER_SOURCE) and b not in first_of:
                    first_of[b] = a
                    out.append({"n": shown[b], "problem": "repeat", "fix": f"looks the same as scene {shown[a]} (similarity {sim:.2f}): show a different picture, layout or visual"})
        for k, im in enumerate(images):
            if k not in first_of and detail(im) < EMPTY:
                out.append({"n": shown[k], "problem": "empty", "fix": "almost nothing is drawn: fill the frame (bigger words, the product, a picture)"})
        return out

    def look(self, scene_ids: list[str] | None = None, frames: list[dict] | None = None, taste: bool = True) -> dict:
        """Look at the video (or some scenes). `frames`: [{id, path}] already sampled (review); else stills are shot.
        taste=False: only what is measured (repeats, empty frames), no vision call: the agent's look after its own edit
        (taste verdicts there made a 4B agent rebuild scenes the user never asked about, chasing "dull" and "cluttered").
        Returns {image (base64 sheet), verdicts: [{n, id, problem, fix}], overall, text}."""
        pid = self.pid
        p = node.project(pid)
        pos = {s["id"]: i for i, s in enumerate(p["scenes"])}
        if frames is None:
            frames = node.post(f"/api/internal/projects/{pid}/stills", {"scenes": scene_ids or [], "fracs": [0.65]})["stills"]
        frames = sorted((f for f in frames if f["id"] in pos), key=lambda f: pos[f["id"]])
        if not frames:
            return {"image": "", "verdicts": [], "overall": "", "text": "Nothing to look at yet."}
        images = [load_image(f["path"]) for f in frames]
        tiles = [(f"{pos[f['id']] + 1}", im) for f, im in zip(frames, images)]
        image = contact_sheet(tiles)
        shown = [pos[f["id"]] + 1 for f in frames]
        measured = self._measured(shown, images, [str(p["scenes"][n - 1]["props"].get("asset") or "") for n in shown])
        # What the look may name, and which of the agent's tools fixes each (prompts/look_problems.json).
        problems = prompts.data("look_problems")
        judged = {k: v["means"] for k, v in problems.items() if k not in MEASURED}
        lines = "\n".join(self._scene_line(n, p["scenes"][n - 1]) for n in shown)
        b = p["brief"]

        def check(v: dict) -> tuple[dict, list[str]]:
            bad = [x["n"] for x in v["scenes"] if x["n"] not in shown]
            seen: set = set()
            v["scenes"] = [x for x in v["scenes"] if x["n"] in shown and not (x["n"] in seen or seen.add(x["n"]))]
            return v, [f"scene numbers must be ones on the sheet ({', '.join(map(str, shown))}); not: {bad}"] if bad else []

        res = {"overall": "", "scenes": []} if not taste else structured(
            "vision",
            task="look",
            system=prompts.line("look_system"),
            schema={"type": "object", "required": ["overall", "scenes"], "properties": {
                "overall": {"type": "string", "maxLength": 220, "description": "the video's biggest visual weakness, or what works, in one sentence"},
                "scenes": {"type": "array", "maxItems": min(4, len(shown)), "items": {"type": "object", "required": ["n", "problem", "fix"], "properties": {
                    "n": {"type": "integer"},
                    "problem": {"type": "string", "enum": list(judged)},
                    "fix": {"type": "string", "maxLength": 120, "description": "one concrete change that fixes it"}}}}}},
            prompt=prompts.render("look", product=b["product"], description=clip(b["description"], 200), scenes=lines,
                                  problems="\n".join(f"- {k}: {v}" for k, v in judged.items())),
            images=[image],
            check=check,
        )
        flagged = {m["n"] for m in measured}
        verdicts = [{**m, "id": p["scenes"][m["n"] - 1]["id"]} for m in measured] + [
            {"n": x["n"], "id": p["scenes"][x["n"] - 1]["id"], "problem": x["problem"], "fix": x["fix"].strip()} for x in res["scenes"] if x["n"] not in flagged]
        verdicts.sort(key=lambda v: v["n"])
        text = (f"Looked at {len(shown)} scene(s). {res['overall'].strip()}\n"
                + ("\n".join(f"- scene {v['n']}: {problems[v['problem']]['means']}. Fix: {v['fix']} (tool: {problems[v['problem']]['tool']})" for v in verdicts) or "- nothing looks wrong"))
        log(f"look: {len(verdicts)} problem(s) in {len(shown)} scene(s): " + ", ".join(f"{v['n']} {v['problem']}" for v in verdicts), topic="look")
        return {"image": image, "verdicts": verdicts, "overall": res["overall"].strip(), "text": text}
