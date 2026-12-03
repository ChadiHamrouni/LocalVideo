"""Writing scenes: the props of a scene's template (or library animation) and its voice-over line, checked in code
(facts, quoted words, length, language) and retried with the problems named. Rewrites and fixes go through it too.
SceneWriter writes one project's scenes from SceneJobs (models/scene.py); SceneCheck checks each answer."""

from __future__ import annotations

import json
import re
from urllib.parse import quote

from .. import prompts
from ..context import icons, templates
from ..context.facts import SPOKEN_WPS, WORDS_PER_SEC, asset_list, brief_facts, brief_text
from ..context.helpers.text import (
    claimed_numbers, flat, fmt_num, foreign_chars, numbers_in, prop_text, strings_in, text_problems, urls_in, word_count,
)
from ..core import node
from ..core.llm import structured
from ..models.project import Project
from ..models.scene import LIB, SceneJob
from .helpers.director import SCENE_MAX_SEC, beat_of, brand_logo, item_word_cap, library_template, scene_index, values_at

SYSTEM = prompts.text("director")


class SceneCheck:
    """Checks one written scene in code and names every problem for the model's retry. Called with the model's
    answer; returns (the answer as committed: props checked by Node, narration tidied, the user's logo placed; problems)."""

    def __init__(self, p: Project, job: SceneJob, block: dict, *, sample: dict, words: tuple[int, int]):
        self.p, self.beat, self.block, self.block_id, self.lib, self.sample = p, job.beat, block, job.block_id, job.lib, sample
        self.prev, self.exact = job.prev_narration, job.exact
        instruction = self.instruction = job.instruction
        beat = job.beat
        self.min_words, self.max_words = words
        self.asset = job.asset if "asset" in block["schema"].get("properties", {}) else ""
        self.voiced = p["brief"].get("voiceover", True)
        self.facts = brief_text(p)
        self.allowed = set(claimed_numbers(self.facts)) | set(claimed_numbers(instruction)) | set(claimed_numbers(beat["message"]))
        self.known_stats = numbers_in(self.facts)
        # Optional (Settings > strict facts): every figure shown or spoken must come from the facts or the request.
        self.strict = bool(node.settings()["assistant"].get("strictFacts"))
        # A web address is never made up: only ones the brief or the request contain may appear.
        self.allowed_urls = urls_in(f"{self.facts} {instruction}")

    def __call__(self, v: dict) -> tuple[dict, list[str]]:
        props, errs = self.props(v)
        narration = " ".join(v.get("narration", "").split()) if self.voiced else ""
        errs += self.quotes(props, narration)
        errs += self.voice(props, narration) if self.voiced else text_problems(props, f"{self.facts} {self.instruction}")
        errs += self.made_up(props, narration)
        return {"props": props, "narration": narration}, errs

    def props(self, v: dict) -> tuple[dict, list[str]]:
        """Node's structural check, the decisions code already made (the chosen picture, the user's logo), and a
        library item's sample words."""
        if self.asset and isinstance(v.get("props"), dict):
            v["props"]["asset"] = self.asset  # the chosen image is a decision already made, not the model's
        r = (node.check_props(self.p["id"], "hf", {"item": self.lib, "values": v["props"]}) if self.lib
             else node.check_props(self.p["id"], self.block_id, v["props"]))
        props, errs = r["props"], list(r["errors"])
        if isinstance(props, dict) and "logo" in props:
            props["logo"] = brand_logo(self.p, bool(self.block.get("closing")), props)
        # A library item's sample words ("Get HyperFrames") are the example, never this video's text.
        if self.lib and isinstance(v.get("props"), dict):
            copied = [k for k, d in self.sample["props"].items() if isinstance(d, str) and len(d.split()) >= 2 and v["props"].get(k) == d]
            if copied:
                errs.append(f"{', '.join(copied)}: that is the animation's sample text; write this video's own words (or leave it empty)")
        return props, errs

    def quotes(self, props: dict, narration: str) -> list[str]:
        """The user's quoted words, word for word, in what the scene shows or says: small models paraphrase quotes
        (a quoted caption came back with its first words reworded)."""
        said = flat(strings_in(props) + " " + narration)
        return [f'the user asked for these exact words: "{q.strip()}"; use them word for word' for q in self.exact if flat(q) and flat(q) not in said]

    def voice(self, props: dict, narration: str) -> list[str]:
        """The voice-over line: its length, that it names what its beat is about, says something new, and can be spoken."""
        errs = []
        n = word_count(narration)
        if n > self.max_words + 2:
            errs.append(f"narration has {n} words; use at most {self.max_words}")
        # The voice-over is heard: it names who or what its beat is about (capitalized names in the beat's message, not
        # its first word), unless the line before just said them. Keeps lines on their own beat instead of drifting.
        # A message clipped mid-word ("Build your launch..." -> "...Bui…") must not turn the fragment into a name.
        message = re.sub(r"\S*…$", "", self.beat["message"])
        # Capitalized words, with ' or - only between letters ("Crumb's"): a quote around a word ('Task') isn't part of it.
        names = list(dict.fromkeys(re.findall(r"(?<!^)(?<![.!?] )\b[A-Z][a-zA-Z]{2,}(?:['-][a-zA-Z]+)*", message)))
        heard = (narration + " " + self.prev).lower()
        if names and not any(w.lower() in heard for w in names):
            errs.append(f"the narration must say who or what this beat is about: {', '.join(names[:4])}")
        errs += text_problems(props, f"{self.facts} {self.instruction}")
        if re.search(r"[|#*_<>{}\[\]\\]", narration):
            errs.append("the narration is spoken aloud: use words only, no symbols like | # * or brackets")
        # A line that mostly repeats the one before it adds nothing (small models restate when a beat is a follow-up).
        said = set(re.findall(r"[a-z]{4,}", self.prev.lower()))
        mine = set(re.findall(r"[a-z]{4,}", narration.lower()))
        if said and mine and len(mine & said) / len(mine) > 0.6:
            errs.append("the narration repeats the previous line; say what this beat adds")
        if self.min_words and n < self.min_words - 1:
            errs.append(f"narration has only {n} words; write {self.min_words} to {self.max_words} words so the video reaches "
                        f"{self.p['brief']['durationSec']} seconds")
        return errs

    def made_up(self, props: dict, narration: str) -> list[str]:
        """What the facts don't hold: another language or script, figures (strict facts), web addresses."""
        errs = []
        shown = f"{strings_in(props)} {narration}"
        odd = foreign_chars(shown, f"{self.facts} {self.instruction}")
        if odd:
            errs.append(f"write only in the request's language and script; remove: {odd}")
        made = [x for x in claimed_numbers(f"{prop_text(props)} {narration}") if x not in self.allowed] if self.strict else []
        if made:
            errs.append(f"these numbers are not in the facts: {', '.join(map(fmt_num, made))}. Remove them or use only numbers from the facts")
        urls = sorted(u for u in urls_in(shown) if not any(u.startswith(a.split('/')[0]) for a in self.allowed_urls))
        if urls:
            errs.append(f"these web addresses are not in the facts: {', '.join(urls)}. Remove them"
                        + (f" (the only address you may use: {', '.join(sorted(self.allowed_urls))})" if self.allowed_urls else " (the facts give no web address)"))
        for value in [x for f in self.block.get("figures", []) for x in values_at(props, f)] if self.strict else []:
            if isinstance(value, (int, float)) and float(value) not in self.known_stats:
                errs.append(f"{value} is not a number from the brief; use only these numbers: {', '.join(map(fmt_num, sorted(self.known_stats))) or '(none)'}")
        return errs


class SceneWriter:
    """Writes one project's scenes: fill a scene from a SceneJob, rewrite one on request, fix its reported problems."""

    def __init__(self, p: Project):
        self.p = p

    @classmethod
    def of(cls, pid: str) -> SceneWriter:
        return cls(node.project(pid))

    def word_range(self, job: SceneJob, item: dict | None = None) -> tuple[int, int]:
        """(min, max) words for the scene's voice-over line; min 0 = no floor. `job.words` overrides both (a length fit)."""
        d = self.p["brief"]["durationSec"]
        words, instruction, total = job.words, job.instruction, job.total
        # A line never outlasts its visual (SCENE_MAX_SEC minus the pause after it): longer videos get more scenes.
        max_words = words[1] if words else min(max(8, round(d * WORDS_PER_SEC / total) + 4), round((SCENE_MAX_SEC - 1.1) * SPOKEN_WPS))
        # The target length is reached through the voice-over: each line gets a word *range* sized to its
        # share of the video (minus the pause after it). Explicit change requests skip the floor.
        share = max(6, round((d / total - 1.1) * SPOKEN_WPS))
        min_words = words[0] if words else (0 if instruction else max(4, round(share * (0.4 if job.beat["purpose"] == "cta" else 0.8))))
        if item:  # a library animation plays once: a longer line would leave its frame empty after it ends
            max_words = min(max_words, item_word_cap(item))
        # A line the user dictated word for word ("rewrite it to: "...""): their words win over the scene's usual cap (the
        # scene grows to fit). Seen: a 15-word line rejected at 11 words, and the model's shorter rewrite lost "4 billion".
        quoted = [word_count(q) for q in [*re.findall(r"[\"“]([^\"”]{12,})[\"”]", instruction or ""), *job.exact]]
        if quoted:
            max_words = max(max_words, min(30, max(quoted)))
        return min(min_words, max(4, max_words - 3)), max_words  # the floor can never exceed the cap

    def _prompt(self, block: dict, *, product: str, pitch: str, facts: str, tone: str, index: int, total: int, purpose: str, message: str,
                words: str, assets: str, prev: str) -> str:
        """The fill step's prompt (prompts/fill.md); `words` is the voice-over's word rule, "" for a video without one."""
        task = (prompts.render("fill_voiced", words=words, prev=f'"{prev}"' if prev else prompts.line("fill_no_prev"))
                if words else prompts.text("fill_silent"))
        return prompts.render("fill", product=product, pitch=pitch, facts=facts, tone=tone, n=index + 1, total=total, purpose=purpose, message=message,
                              name=block["name"], description=block["description"], assets=assets, task=task)

    def _block(self, job: SceneJob) -> tuple[dict, dict | None]:
        """The template (or library item shaped as one) with its schema narrowed to what this scene may use."""
        p, beat = self.p, job.beat
        item = node.get(f"/api/internal/registry/item/{quote(job.lib)}") if job.lib else None
        block = library_template(item) if item else templates.block(job.block_id)
        if not item:  # icon slots offer the ~30 icons nearest this beat's meaning, not all ~2,000 (a symbol: things only)
            icons.narrow_schema(block["schema"], f"{beat['message']}. {beat.get('visual', '')}. {p['brief']['product']}",
                                pool=icons.film_set() if block["icon_of_thing"] else None)
        # A scene built to show the user's media picks among what no earlier scene showed (code filters, the model chooses).
        if job.unshown and not job.asset and "asset" in block["schema"].get("required", []):
            block["schema"]["properties"]["asset"] = {**block["schema"]["properties"]["asset"], "enum": job.unshown}
        # The user's logo on a brand card is a rule in code, like their CTA (`brand_logo`): a 4B model offered the
        # field left it empty every time, even when asked "show my logo above the headline".
        if "logo" in block["schema"].get("properties", {}):
            del block["schema"]["properties"]["logo"]
            block["schema"]["required"] = [r for r in block["schema"].get("required", []) if r != "logo"]
        return block, item

    def fill(self, job: SceneJob) -> dict:
        """Props + narration for one scene. A library animation's content values are filled and committed as the "hf" block."""
        p, beat = self.p, job.beat
        block, item = self._block(job)
        takes_asset = "asset" in block["schema"].get("properties", {})
        voiced = p["brief"].get("voiceover", True)
        min_words, max_words = self.word_range(job, item)
        word_rule = f"{min_words} to {max_words} words" if min_words else f"at most {max_words} words"

        # The few-shot example is the template's own, about its own (unrelated) subject: it teaches the format only.
        ex = block["example"]
        example_prompt = self._prompt(
            block, product=ex.get("subject") or "Example", pitch=ex.get("about") or "an example video", facts=ex.get("about") or "", tone="clear, concrete",
            index=1, total=6, purpose=(block["purposes"] or ["point"])[0], message=ex["message"],
            words="at most 22 words" if voiced else "", assets="", prev="",
        )
        b = p["brief"]
        prompt = self._prompt(
            block, product=b["product"], pitch=b["description"][:220], facts=brief_facts(b), tone=b["tone"], index=job.index, total=job.total,
            purpose=beat["purpose"], message=beat["message"], words=word_rule if voiced else "", assets=asset_list(p), prev=job.prev_narration,
        )
        if job.current:
            prompt += "\n\n" + prompts.line("fill_current", current=json.dumps(job.current, ensure_ascii=False))
        if job.instruction:
            prompt += "\n\n" + prompts.line("fill_change", instruction=job.instruction)
        if job.asset and takes_asset:
            a = next((x for x in p["assets"] if x["id"] == job.asset), None)
            prompt += "\n\n" + prompts.line("fill_asset", asset=job.asset, caption=f" ({a['caption']})" if a and a.get("caption") else "")

        schema = (
            {"type": "object", "properties": {"props": block["schema"], "narration": {"type": "string", "minLength": 3, "maxLength": 300}}, "required": ["props", "narration"]}
            if voiced
            else {"type": "object", "properties": {"props": block["schema"]}, "required": ["props"]}
        )
        return structured(
            "planner",
            task=f"fill:{job.block_id}",
            system=SYSTEM,
            schema=schema,
            examples=[(example_prompt, {"props": ex["props"], "narration": ex["narration"]} if voiced else {"props": ex["props"]})],
            prompt=prompt,
            check=SceneCheck(p, job, block, sample=ex, words=(min_words, max_words)),
        )

    def edit(self, sid: str, instruction: str, *, words: tuple[int, int] | None = None, exact: list[str] | None = None) -> Project:
        """Rewrite one scene as asked, keeping its template."""
        p = self.p
        i = scene_index(p, sid)
        s = p["scenes"][i]
        prev = p["scenes"][i - 1]["narration"] if i > 0 else ""
        # A library animation is edited through its own values, not the generic {item, values} props.
        block_id, props = (LIB + s["props"]["item"], s["props"].get("values", {})) if s["block"] == "hf" else (s["block"], s["props"])
        job = SceneJob(beat=beat_of(s), block_id=block_id, index=i, total=len(p["scenes"]), prev_narration=prev, instruction=instruction,
                       current={"props": props, "narration": s["narration"]}, words=words, exact=exact or [])
        f = self.fill(job)
        # The user dictated one part (the words on screen or the voice-over): the other part stays as it was (seen: a new
        # caption came back with the voice-over rewritten too).
        quotes = [flat(q) for q in job.exact if flat(q)]
        if quotes and s["block"] != "hf":
            on_screen = all(q in flat(prop_text(f["props"])) for q in quotes) and not any(q in flat(f["narration"]) for q in quotes)
            spoken = all(q in flat(f["narration"]) for q in quotes) and not any(q in flat(prop_text(f["props"])) for q in quotes)
            if on_screen:
                f["narration"] = s["narration"]
            elif spoken:
                f["props"] = s["props"]
        self.p = node.patch_scene(p["id"], sid, {"props": f["props"], "narration": f["narration"]})
        return self.p

    def autofix(self, sid: str) -> Project:
        """Turn a scene's reported issues into a concrete change request."""
        s = self.p["scenes"][scene_index(self.p, sid)]
        visual = [i["message"] for i in s["issues"] if i["source"] != "audio" and i["severity"] != "info"]
        audio = [i["message"] for i in s["issues"] if i["source"] == "audio"]
        if not visual and not audio:
            return self.p
        asks = []
        if visual:
            asks.append(prompts.line("autofix_visual", problems=" | ".join(visual)))
        if audio:
            asks.append(prompts.line("autofix_audio"))
        return self.edit(sid, " ".join(asks))
