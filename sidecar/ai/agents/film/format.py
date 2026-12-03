"""How a film is told and who narrates it. The options are described in prompts/film.json (structures with their acts,
narrator voices); one short call lets the model pick one of each for the film, and code applies the choice: the acts the
planner writes in, what each act means for the cut (its roles), the narrator's voice and pace."""

from __future__ import annotations

from ... import prompts
from ...context.helpers.text import clip
from ...core.jobs import log
from ...core.llm import structured
from ...models.film import Narrator, Structure

# When the choice call fails: the film is told as before the choice existed.
DEFAULT_STRUCTURE = "trailer"
DEFAULT_NARRATOR = "deep-trailer"


def choose_format(request: str, facts: str, voiced: bool) -> tuple[Structure, Narrator | None]:
    """The film's structure, and its narrator when it has a voice-over: the model picks from the described options."""
    film = prompts.film()
    structures, narrators = film.structures, film.narrators
    picks = {"structure": {"type": "string", "enum": list(structures)}}
    if voiced:
        picks["narrator"] = {"type": "string", "enum": list(narrators)}
    try:
        v = structured(
            "planner",
            task="film-format",
            system=prompts.line("film_format_system"),
            prompt=prompts.render(
                "film_format", request=clip(request, 600), facts=clip(facts, 400),
                structures="\n".join(f"- {k}: {s.means}" for k, s in structures.items()),
                narrators=prompts.line("film_narrators", narrators="\n".join(f"- {k}: {n.means}" for k, n in narrators.items())) if voiced else "",
            ),
            schema={"type": "object", "required": ["reason", *picks], "properties": {
                "reason": {"type": "string", "maxLength": 120, "description": "one short reason"}, **picks}},
        )
    except Exception as e:
        log(f"film format: kept the defaults ({e})", "warn", topic="film")
        v = {"structure": DEFAULT_STRUCTURE, "narrator": DEFAULT_NARRATOR}
    structure = structures[v["structure"]]
    voice = narrators[v.get("narrator") or DEFAULT_NARRATOR] if voiced else None
    log(f"film format: {structure.id} ({' > '.join(structure.ids)})" + (f", narrator {voice.id} ({voice.voice})" if voice else ""), topic="film")
    return structure, voice
