"""Assembling a film: the cut list becomes scenes. Cuts land on the music's beat, narrator lines follow each other,
each cut shows a picture of the user's (each once while others remain), then the music and voice are mixed and the
shots pre-render in the background."""

from __future__ import annotations

from ... import prompts
from ...context import vocab
from ...context.helpers.text import clip
from ...core import node
from ...core.jobs import check_cancel, log, progress
from ..helpers.film import frame_for
from .cutting import allocate_beats
from ...models.film import Structure


def fresh(options: list[str], used: dict[str, int], prefer: str = "") -> str:
    """The preferred option if unused, else the least-used one (ties keep the given order)."""
    if prefer and used.get(prefer, 0) == 0:
        return prefer
    return min(options, key=lambda o: (used.get(o, 0), o != prefer))


class Assembler:
    def __init__(self, st: dict):
        self.pid, self.seconds, self.plan, self.look = st["pid"], st["seconds"], st["plan"], st["look"]
        self.structure: Structure = st["structure"]
        self.shots, self.lines, self.track = st["shots"], st["lines"], st.get("track")
        self.win_for, self.clips, self.pool, self.all_ids = st.get("win_for", {}), st.get("clips", {}), st.get("pool", {}), st.get("all_ids", [])
        self.pacing = prompts.looks()[self.look].film  # this look's pacing (looks.json)
        rhythm = prompts.film().rhythm
        self.layouts = [x for x in rhythm.collage_layouts if x in vocab.collage_layouts()] or vocab.collage_layouts()
        self.few_photo_styles = [x for x in rhythm.few_photos if x in vocab.type_styles()]
        # What each asset is (photo, screenshot, ui...): screenshots go into device frames, never a cropping zoom.
        assets = node.project(self.pid)["assets"]
        self.category = {a["id"]: a.get("category", "") for a in assets}
        # Clips a still shot may take once the photos are used up (before any picture is shown twice).
        self.videos = [a["id"] for a in assets if a["kind"] == "video"]
        self.bpm = self.track["bpm"] if self.track else vocab.bpm(self.look)
        self.beat = 60.0 / self.bpm
        # Nothing twice while something unused remains: pictures, type styles, camera moves, collage layouts.
        self.shown: dict[str, int] = {}
        self.styles_used: dict[str, int] = {}
        self.cams_used: dict[str, int] = {}
        self.used_until: dict[str, float] = {}  # how far into each clip earlier cuts played
        self.rot = 0
        self.last_shown = ""  # the picture the previous cut showed: the next cut shows another one
        self.n_framed = self.n_collage = 0

    # ------------------------------------------------------------ timing
    def few_photos(self) -> None:
        """Few photos for many shots: alternate in kinetic type (with taglines) rather than repeating one picture."""
        photo_shots = [i for i, x in enumerate(self.shots[:-1]) if x["kind"] == "photo" and i not in self.win_for]
        if self.all_ids and len(photo_shots) > 2.5 * len(self.all_ids):
            tags = [t for t in self.plan.get("taglines") or [] if t.strip()]
            for j, i in enumerate(photo_shots):
                if j % 3 == 2 and tags and self.few_photo_styles:
                    self.shots[i]["kind"], self.shots[i]["text"] = "type", tags[(j // 3) % len(tags)]
                    self.shots[i]["type_style"] = self.few_photo_styles[j % len(self.few_photo_styles)]

    def at(self, k: int) -> float:
        """The time of beat k: the track's detected beats (the edit is cut to the music), else a fixed grid."""
        grid = self.grid
        if grid and k < len(grid):
            return grid[k]
        base = grid[-1] if grid else self.offset
        return base + (k - (len(grid) - 1 if grid else 0)) * self.beat

    def timeline(self) -> None:
        self.grid = [b for b in (self.track["beats"] if self.track else []) if b < self.seconds + 1]
        self.offset = self.grid[0] if self.grid else 0.0
        total_beats = max(len(self.shots) + 2, sum(1 for b in self.grid if b <= self.seconds) if self.grid else round(self.seconds / self.beat))
        lift = allocate_beats(self.shots, total_beats, self.beat, self.lines[-1] if self.lines else "", (self.track or {}).get("energy") or [],
                              self.structure.from_lift)
        if lift is not None:
            log(f"film: the {next(iter(self.structure.lift_acts), 'lift')} act starts on the music's lift (beat {lift}, {self.at(lift):.1f}s)", topic="film")
        cum, self.starts = 0, []
        for x in self.shots:
            self.starts.append(0.0 if not self.starts else self.at(cum))
            cum += x["beats"]
        self.end_t = self.at(cum)

    def span(self, i: int) -> float:
        return (self.starts[i + 1] if i + 1 < len(self.shots) else self.end_t) - self.starts[i]

    def narration(self) -> dict[int, str]:
        """Narrator lines follow each other (never overlapping, ~2.3 words/s at 0.9 speed); the title line lands on the final shot."""
        vo_at: dict[int, str] = {}
        cursor = 0.3
        for line in self.lines[:-1]:
            i = next((j for j in range(len(self.shots) - 1) if self.starts[j] >= cursor and j not in vo_at), None)
            if i is None:
                break
            vo_at[i] = line
            cursor = self.starts[i] + len(line.split()) / 2.3 + 0.7
        if self.lines:
            vo_at[len(self.shots) - 1] = self.lines[-1]
        return vo_at

    def slow_cuts(self) -> list[int]:
        """Real time by default. Slow motion only for the biggest moments: the longest clip cut of each act that may
        slow down (the later act first), as many as the look allows. Everything in slow motion read as a slideshow."""
        slow: list[int] = []
        for act in self.structure.slow_acts:
            cand = [i for i in self.win_for if self.shots[i].get("act") == act and self.span(i) >= 1.6]
            if cand:
                slow.append(max(cand, key=self.span))
        return slow[: self.pacing.slow_motion_cuts]

    # ------------------------------------------------------------ pictures
    def pick(self, mine: list[str], k: int = 0) -> str:
        """Each picture once: this shot's best matches first, then any photo or clip the film has not shown, else the
        least-shown one (never the picture the previous cut showed while another exists). Seen: all 10 photos used,
        then a photo repeated while 5 clips were never shown."""
        src = mine or self.all_ids
        if not src:
            return "none"
        self.rot += 1
        order = [src[(k + self.rot + j) % len(src)] for j in range(len(src))] + [a for a in self.all_ids if a not in src] + [v for v in self.videos if v not in src]
        return min(order, key=lambda a: (self.shown.get(a, 0), a == self.last_shown, a not in src, order.index(a)))

    def clip_shot(self, i: int, x: dict, w: dict, hold: float, slow: list[int]) -> dict:
        """A cut on one of the user's clips: from the scored moment, or right after what an earlier cut already showed
        of it; inside the clip (one continuous shot), slowing down rather than running past its end."""
        fast = self.pacing.fast_action and x["beats"] <= 1 and x.get("act") in self.structure.lift_acts
        rate = 0.5 if i in slow else (1.6 if fast else 1.0)
        clean = float(w.get("clean") or 0.0)
        s0 = self.used_until[w["asset"]] if w["asset"] in self.used_until else float(w["start"])
        if clean:
            if s0 + hold * rate > clean:
                s0 = w["start"] if w["start"] + hold * rate <= clean else max(0.0, clean - hold * rate)
            if hold * rate > clean and rate >= 1 and hold * 0.5 <= clean:
                rate, s0 = 0.5, max(0.0, min(w["start"], clean - hold * 0.5))
        self.used_until[w["asset"]] = s0 + hold * rate
        return {"asset": w["asset"], "camera": x["camera"], "text": x["text"] if x["text_style"] != "none" else "", "textStyle": x["text_style"],
                "focus": "center", "start": round(s0, 2), "speed": {0.5: "slow", 1.6: "fast"}.get(rate, "normal")}

    def still_shot(self, x: dict, mine: list[str], hold: float) -> dict:
        props = {"asset": self.pick(mine), "camera": x["camera"], "text": x["text"] if x["text_style"] != "none" else "", "textStyle": x["text_style"], "focus": "center"}
        if props["asset"] in self.videos:  # a clip taken as a still shot: start where earlier cuts of it left off
            s0 = self.used_until.get(props["asset"], 0.5)
            self.used_until[props["asset"]] = s0 + hold
            props.update(start=round(s0, 2), speed="normal")
        props["frame"] = frame_for(self.category.get(props["asset"], ""), self.n_framed, bool(props["text"]))
        if props["frame"] == "split":
            props["asset2"] = next((a for a in self.all_ids if a != props["asset"]), "")
        self.n_framed += 1
        return props

    def type_card(self, x: dict) -> dict:
        styles = [t for t in vocab.type_styles() if t != "title" and (t != "mask" or self.all_ids)]  # image-filled letters need an image
        style = fresh(styles, self.styles_used, x["type_style"] if x["type_style"] != "title" else "")
        self.styles_used[style] = self.styles_used.get(style, 0) + 1
        backs = (self.all_ids if style == "mask" else list(self.clips.values()) + self.all_ids) or ["none"]
        return {"text": x["text"][:60], "style": style, "asset": min(backs, key=lambda a: (self.shown.get(a, 0), backs.index(a)))}

    def cut(self, i: int, x: dict, hold: float, slow: list[int], end_back: str) -> tuple[str, dict]:
        """The block and props of cut i."""
        mine = self.pool.get(x["photo"]) or []
        is_end = i == len(self.shots) - 1
        kind = x["kind"]
        if kind == "collage" and len(set(mine + self.all_ids)) < 2:
            kind = "photo"
        if kind == "type" and not is_end and not x["text"].strip():
            kind = "photo"  # never fall back to the title mid-film
        w = self.win_for.get(i)
        if kind == "photo" and not w and not self.all_ids:
            if self.win_for:  # borrow a clip rather than show an empty frame
                w = list(self.win_for.values())[i % len(self.win_for)]
            elif x.get("icon"):  # no photos or clips at all: the icon of the thing this shot shows, named under it
                kind = "symbol"
            else:  # nothing to picture (an icon for every thing is used): the words carry the shot
                tags = [t for t in self.plan.get("taglines") or [] if t.strip()]
                said = {y["text"].strip().lower() for j, y in enumerate(self.shots) if j != i and y["text"].strip()}
                kind, x["text"] = "type", x["text"] or next((t for t in tags if t.strip().lower() not in said), "") or self.plan["title"]
        if kind == "photo" and w:
            return "shot", self.clip_shot(i, x, w, hold, slow)
        if kind == "photo":
            return "shot", self.still_shot(x, mine, hold)
        if kind == "collage":
            src = sorted(dict.fromkeys((mine or []) + self.all_ids), key=lambda a: self.shown.get(a, 0))
            props = {"assets": src[:3] if len(src) >= 3 else src[:2], "layout": self.layouts[self.n_collage % len(self.layouts)], "text": x["text"]}
            self.n_collage += 1
            return "collage", props
        if kind == "symbol":
            return "symbol", {"icon": x["icon"], "text": x.get("caption", "")[:60]}
        if is_end:  # the end card: the title, big and centred, over the backdrop act's picture
            return "type", {"text": self.plan["title"][:60], "style": "title", "asset": end_back}
        return "type", self.type_card(x)

    # ------------------------------------------------------------ the film
    def run(self) -> dict:
        s = node.settings()
        self.few_photos()
        self.timeline()
        progress("Cutting the film", 0.82)
        base_t = float(s["render"]["transitionSec"]) if s["render"]["transition"] != "none" else 0.0
        trans = vocab.transitions()
        tsec = lambda t: (trans.get(t) if trans.get(t) is not None else base_t)  # noqa: E731
        node.patch_project(
            self.pid, clearScenes=True, status="planning", brief={"voiceover": bool(self.lines), "durationSec": self.seconds},
            musicTrack={"file": self.track["rel"], "bpm": self.track["bpm"], "offset": self.offset} if self.track else None,
        )
        vo_at = self.narration()
        slow = self.slow_cuts()
        # End card backdrop: the backdrop act's clip (else any clip or photo).
        backdrop = [self.win_for[i]["asset"] for i in sorted(self.win_for) if self.shots[i].get("act") == self.structure.backdrop]
        end_back = (backdrop or [v["asset"] for v in self.win_for.values()] or self.all_ids or ["none"])[-1]
        for i, x in enumerate(self.shots):
            check_cancel()
            nxt = self.shots[i + 1]["transition"] if i + 1 < len(self.shots) else None
            nxt_start = self.starts[i + 1] if i + 1 < len(self.shots) else self.end_t
            hold = round(nxt_start - self.starts[i] + (tsec(nxt) if nxt else 0), 3)
            block, props = self.cut(i, x, hold, slow, end_back)
            if block == "shot":  # one camera move per cut while unused ones remain
                props["camera"] = fresh(vocab.cameras(), self.cams_used, props.get("camera", ""))
                self.cams_used[props["camera"]] = self.cams_used.get(props["camera"], 0) + 1
            for a in [props.get("asset"), props.get("asset2"), *(props.get("assets") or [])]:
                if a and a != "none":
                    self.shown[a] = self.shown.get(a, 0) + 1
            self.last_shown = props.get("asset", "") if block == "shot" else ""
            node.add_scene(self.pid, {
                "purpose": "hook" if i == 0 else "cta" if i == len(self.shots) - 1 else "feature",
                "message": clip(x["photo"] or x["text"] or self.plan["title"], 120) or "Shot", "block": block, "props": props,
                "narration": vo_at.get(i, ""), "voSpill": i in vo_at, "voice": False, "hold": hold, "transition": x["transition"] if i > 0 else "cut",
            })
        progress("Mixing music and narration", 0.9)
        try:
            node.music(self.pid)
        except Exception as e:
            log(f"music failed: {e}", "warn", topic="film")
        if vo_at:
            try:
                node.voice(self.pid)  # recordings come from the narration branch's cache
            except Exception as e:
                log(f"voice-over failed: {e}", "warn", topic="film")
        node.patch_project(self.pid, status="ready")
        try:
            r = node.prerender(self.pid)  # shots render in the background now; Export then only mixes
            log(f"pre-rendering {r.get('scenes', 0)} shots in the background", topic="film")
        except Exception as e:
            log(f"pre-render not started: {e}", "warn", topic="film")
        return {
            "look": self.look, "structure": self.structure.id, "shots": len(self.shots), "photos": len(self.all_ids), "clips": len(set(self.clips.values())),
            "bpm": round(self.bpm), "runtime": self.end_t, "title": self.plan["title"], "lines": len(vo_at), "music": "MusicGen" if self.track else "built-in composer",
        }
