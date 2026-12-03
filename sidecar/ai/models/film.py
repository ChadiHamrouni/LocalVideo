"""Film mode's option sets and graph state.

prompts/film.json (narrators, structures, rhythm) and prompts/looks.json (style, music, transitions, film pacing) are
edited by hand, so they are validated when loaded: an unknown key (a typo such as "more_cut"), a missing field or a
structure without its lift act fails at startup with the file and field named, not minutes into a film. Keys
starting with "_" are notes for people and are dropped before validation."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from pydantic import BaseModel, ConfigDict, Field, model_validator


def drop_notes(v: Any) -> Any:
    """The JSON without its "_" note keys, at any depth."""
    if isinstance(v, dict):
        return {k: drop_notes(x) for k, x in v.items() if not str(k).startswith("_")}
    if isinstance(v, list):
        return [drop_notes(x) for x in v]
    return v


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FillerShot(_Strict):
    """A shot code adds to an act the plan pictures nothing in."""

    photo: str = Field(min_length=2)
    camera: str | None = None
    beats: int | None = Field(default=None, ge=1, le=8)


class Act(_Strict):
    id: str = Field(min_length=2)
    what: str = Field(min_length=3)  # what the planner is told this act shows
    shots: str = Field(pattern=r"^\d+(-\d+)?$")  # how many different shots, like "2-3"
    more_cuts: bool = False  # takes the extra cuts first (a montage act)
    lift: bool = False  # starts where the music lifts
    slow: bool = False  # its longest clip cut may play in slow motion
    backdrop: bool = False  # its clip plays behind the end card
    picture: tuple[FillerShot, ...] = ()

    def prompt_line(self) -> str:
        return f"- {self.id} ({'1 shot' if self.shots == '1' else f'{self.shots} shots'}): {self.what}"


class Structure(_Strict):
    """A film's acts in order, and what code does with each."""

    id: str = ""
    means: str = Field(min_length=3)  # what the model is told this structure is for
    default: str = ""  # the act of a shot without a valid one (the first act when empty)
    acts: tuple[Act, ...] = Field(min_length=2)

    @model_validator(mode="after")
    def _check(self) -> Structure:
        ids = [a.id for a in self.acts]
        if len(set(ids)) != len(ids):
            raise ValueError(f"act ids repeat: {ids}")
        if self.default and self.default not in ids:
            raise ValueError(f"default act {self.default!r} is not one of {ids}")
        if sum(a.lift for a in self.acts) != 1:
            raise ValueError("exactly one act must start on the music's lift (\"lift\": true)")
        return self

    @classmethod
    def named(cls, sid: str) -> Structure:
        from .. import prompts

        return prompts.film().structures[sid]

    @property
    def ids(self) -> list[str]:
        return [a.id for a in self.acts]

    @property
    def fallback(self) -> str:
        return self.default or self.acts[0].id

    def order(self, act: str) -> int:
        return self.ids.index(act)

    @property
    def last(self) -> str:
        """The act of the end card."""
        return self.acts[-1].id

    @property
    def from_lift(self) -> set[str]:
        """The act that starts on the music's lift and every act after it."""
        i = next(k for k, a in enumerate(self.acts) if a.lift)
        return set(self.ids[i:])

    @property
    def lift_acts(self) -> set[str]:
        return {a.id for a in self.acts if a.lift}

    @property
    def more_cut_acts(self) -> set[str]:
        return {a.id for a in self.acts if a.more_cuts}

    @property
    def slow_acts(self) -> list[str]:
        """Acts whose longest clip cut may play in slow motion, the later (bigger) moment first."""
        return [a.id for a in reversed(self.acts) if a.slow]

    @property
    def backdrop(self) -> str:
        return next((a.id for a in reversed(self.acts) if a.backdrop), self.last)


class Narrator(_Strict):
    id: str = ""
    means: str = Field(min_length=3)  # what the model is told this voice is for
    voice: str = Field(min_length=2)  # a Pocket TTS voice id (localreel.config.json)
    speed: float = Field(ge=0.5, le=2.0)
    lines: str = Field(min_length=3)  # how the planner writes its lines


class Rhythm(_Strict):
    """Cycles code walks through when it adds kinetic type or a collage (ids the renderer knows)."""

    type_cards: tuple[str, ...] = Field(min_length=1)
    few_photos: tuple[str, ...] = Field(min_length=1)
    collage_layouts: tuple[str, ...] = Field(min_length=1)


class FilmOptions(_Strict):
    """prompts/film.json."""

    narrators: dict[str, Narrator] = Field(min_length=1)
    structures: dict[str, Structure] = Field(min_length=1)
    rhythm: Rhythm

    @model_validator(mode="before")
    @classmethod
    def _ids(cls, v: Any) -> Any:
        v = drop_notes(v)
        for group in ("narrators", "structures"):
            for k, x in (v.get(group) or {}).items():
                if isinstance(x, dict):
                    x.setdefault("id", k)
        return v

    @model_validator(mode="after")
    def _voices(self) -> FilmOptions:
        from ..core.config import speech

        voices = {v[0] for v in speech()["tts"]["pocket-tts"]["voices"]}
        bad = {k: n.voice for k, n in self.narrators.items() if n.voice not in voices}
        if bad:
            raise ValueError(f"narrator voices not in localreel.config.json pocket-tts voices: {bad}")
        return self


class FilmPacing(_Strict):
    """How a look cuts a film."""

    cut_sec: float = Field(ge=0.4, le=4.0)  # the average cut
    accents: tuple[str, ...] = Field(min_length=1)  # transitions a run of identical cuts gets every few shots
    slow_motion_cuts: int = Field(ge=0, le=4)
    fast_action: bool = False  # 1-beat cuts in the lift act play fast


class Look(_Strict):
    """One look in prompts/looks.json: pace, camera and grade."""

    key: str = Field(pattern=r"^[A-G][#b]?-?\d$")  # the tonic of its minor key for the composer, like "A3" (media/music.py)
    style: str = Field(min_length=3)  # what the model is told the look is
    music: str = Field(min_length=3)  # MusicGen's prompt for it
    transitions: tuple[str, ...] = Field(min_length=1)  # how storyboard scenes enter, in turn
    film: FilmPacing


class FilmState(TypedDict):
    """The film graph's state (agents/film/graph.py). Each node returns only the keys it sets."""

    pid: str
    request: str
    seconds: int
    look_req: str
    voiceover: bool
    structure: Structure
    voice: Narrator | None
    plan: dict
    shots: list
    lines: list
    look: str
    track: Any
    win_for: dict
    clips: dict
    pool: dict
    all_ids: list
    result: dict
    timings: Annotated[dict, operator.or_]
    notes: Annotated[list, operator.add]
