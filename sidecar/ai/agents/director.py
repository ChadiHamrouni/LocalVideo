"""Hierarchical director: makes and changes narrated storyboards from the steps in brief.py, planner.py, writer.py
and length.py. Each step is a short, single-purpose, schema-constrained LangChain call:

  1. brief     (planner)  free text -> structured facts
  2. outline   (planner)  brief -> beats
  3. template  (router)   beat -> block id or library animation (enum of the few that fit)
  4. fill      (planner)  beat + JSON Schema -> props + narration (one few-shot example)

Code, not the model, handles validation, timing and ordering. Results are committed through the Node
API, which re-voices the narration and recomputes durations.
"""

from __future__ import annotations

from ..context import templates
from ..models.scene import LIB
from ..core import node
from ..core.jobs import check_cancel, log, progress
from ..models.project import Beat, Project
from ..models.scene import SceneJob
from .helpers.director import beat_of, fallback_block, scene_index, total_duration, transition_for
from .length import fit_length
from .planner import Planner
from .writer import SceneWriter


class Director:
    """Makes and changes one project's narrated storyboard."""

    def __init__(self, pid: str):
        self.pid = pid

    def _hold(self, p: Project, scenes: int) -> float:
        """A scene's length without a voice-over (an equal share); 0 lets the voice-over time it."""
        return 0 if p["brief"].get("voiceover", True) else round(p["brief"]["durationSec"] / scenes, 2)

    def storyboard(self) -> Project:
        pid = self.pid
        p = node.patch_project(pid, clearScenes=True, status="planning")
        try:
            planner, writer = Planner(p), SceneWriter(p)
            progress("outlining", 0.02)
            beats = planner.outline()
            log(f"outline: {' > '.join(b['purpose'] for b in beats)}", topic="plan")
            # Stage-batched: every router call first, then every planner call (no model swaps between them).
            block_ids: list[str] = []
            for i, beat in enumerate(beats):
                progress(f"choosing template {i + 1}/{len(beats)}", 0.05 + 0.15 * i / len(beats))
                block_ids.append(planner.choose_block(beat, block_ids, last=i == len(beats) - 1))
            log(f"templates: {', '.join(block_ids)}", topic="plan")

            prev = ""
            media = [a["id"] for a in p["assets"] if a["kind"] in ("image", "video")]
            shown: set[str] = set()
            for i, beat in enumerate(beats):
                progress(f"writing scene {i + 1}/{len(beats)}: {beat['purpose']}", 0.2 + 0.7 * i / len(beats))
                block_id = block_ids[i]
                job = SceneJob(beat=beat, block_id=block_id, index=i, total=len(beats), prev_narration=prev, unshown=[m for m in media if m not in shown])
                try:
                    f = writer.fill(job)
                except Exception as e:
                    check_cancel()
                    # Graceful degradation: one stubborn scene never sinks the storyboard. Another template first; if that
                    # fails too, the beat is left out (the rest of the video still gets made).
                    block_id = fallback_block(beat["purpose"], block_ids[:i] + block_ids[i + 1 :])
                    block_ids[i] = block_id
                    log(f"scene {i + 1}: {e} -> falling back to {block_id}", "warn", topic="plan")
                    try:
                        f = writer.fill(job.model_copy(update={"block_id": block_id}))
                    except Exception as e2:
                        check_cancel()
                        log(f"scene {i + 1} left out: {e2}", "warn", topic="plan")
                        continue
                block = "hf" if block_id.startswith(LIB) else block_id
                p = node.add_scene(pid, {"purpose": beat["purpose"], "message": beat["message"], "visual": beat.get("visual", ""), "block": block, "props": f["props"],
                                         "narration": f["narration"], "voice": False, "hold": self._hold(p, len(beats)),
                                         "transition": transition_for(p["theme"].get("look", "clean"), i, beat["purpose"])})
                prev = f["narration"]
                shown.update(x for x in [f["props"].get("asset"), *(f["props"].get("assets") or [])] if isinstance(x, str))
            progress("recording the voice-over", 0.92)
            try:
                node.voice(pid)
            except Exception as e:
                log(f"voice-over skipped: {e}", "warn", topic="voice")
                return node.patch_project(pid, status="ready")
            # Small models miss the target length; one measured correction pass over the voiced lines.
            progress("fitting the length", 0.95)
            fit_length(pid, p["brief"]["durationSec"])
            return node.patch_project(pid, status="ready")
        except Exception:
            node.patch_project(pid, status="ready")
            raise

    def regenerate(self, sid: str, block_id: str | None = None, *, asset: str = "", instruction: str = "", exact: list[str] | None = None) -> Project:
        """Write one scene again, on the given template or one the planner picks."""
        p = node.project(self.pid)
        i = scene_index(p, sid)
        s = p["scenes"][i]
        beat = beat_of(s)
        # Everything else in the video, ending with the scene just before this one.
        used = [LIB + x["props"].get("item", "") if x["block"] == "hf" else x["block"] for x in p["scenes"][i + 1 :] + p["scenes"][:i]]
        block_id = block_id or Planner(p).choose_block(beat, used, last=i == len(p["scenes"]) - 1)
        prev = p["scenes"][i - 1]["narration"] if i > 0 else ""
        f = SceneWriter(p).fill(SceneJob(beat=beat, block_id=block_id, index=i, total=len(p["scenes"]), prev_narration=prev, asset=asset,
                                         instruction=instruction, exact=exact or []))
        return node.patch_scene(self.pid, sid, {"block": "hf" if block_id.startswith(LIB) else block_id, "props": f["props"], "narration": f["narration"]})

    def add(self, at: int, block_id: str, about: str, *, asset: str = "") -> Project:
        """Insert a new scene at 0-based position `at` (new content goes before a closing call to action)."""
        p = node.project(self.pid)
        n = len(p["scenes"])
        at = max(0, min(n, at))
        info = templates.block(block_id)
        if not info.get("closing") and at == n and n and p["scenes"][-1]["purpose"] == "cta":
            at = n - 1
        purpose = ("cta" if p["brief"].get("cta") else "ending") if info.get("closing") else "proof" if info.get("numbers") else "point"
        beat: Beat = {"purpose": purpose, "message": about, "visual": ""}
        prev = p["scenes"][at - 1]["narration"] if at > 0 else ""
        f = SceneWriter(p).fill(SceneJob(beat=beat, block_id=block_id, index=at, total=n + 1, prev_narration=prev, asset=asset))
        return node.add_scene(self.pid, {"at": at, "purpose": purpose, "message": about[:140] or "New scene", "block": block_id, "props": f["props"],
                                         "narration": f["narration"], "hold": self._hold(p, n + 1),
                                         "transition": transition_for(p["theme"].get("look", "clean"), at, purpose)})

    def set_voiceover(self, on: bool) -> dict:
        """Turn narration on (rewrites the storyboard with a voice-over) or off (clears it, times scenes by length)."""
        pid = self.pid
        node.patch_project(pid, brief={"voiceover": on})
        if on:
            self.storyboard()
            return {"runtime": fit_length(pid, node.project(pid)["brief"]["durationSec"])}
        p = node.project(pid)
        share = round(p["brief"]["durationSec"] / max(1, len(p["scenes"])), 2)
        for s in p["scenes"]:
            node.patch_scene(pid, s["id"], {"narration": "", "hold": share})
        return {"runtime": total_duration(node.project(pid))}

    def resize(self, secs: int) -> float:
        """A new target length that keeps the user's scenes: the voice-over lines are stretched or trimmed to fit.
        (An empty project gets a storyboard.) Returns the measured runtime."""
        secs = max(10, min(180, int(secs)))
        p = node.patch_project(self.pid, brief={"durationSec": secs})
        if not p["scenes"]:
            self.storyboard()
        return fit_length(self.pid, secs)
