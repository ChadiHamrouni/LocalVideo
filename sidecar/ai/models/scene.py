"""What the scene writer is asked to write (agents/writer.py)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .project import Beat

LIB = "lib:"  # a block id with this prefix is a library animation (context/visuals.py)


class SceneJob(BaseModel):
    """One scene for the writer: what it is about, where it sits, which visual shows it, and what the user asked.
    The director and the agent's tools build it; it is checked here once (a word range that makes sense, a position
    inside the video, the user's quoted words trimmed), so the writer and its checks can rely on it."""

    model_config = ConfigDict(extra="forbid")

    beat: Beat
    block_id: str = Field(min_length=1)  # a template id, or "lib:<name>" for a library animation
    index: int = Field(ge=0)  # 0-based position in the video
    total: int = Field(ge=1)  # scenes in the video
    prev_narration: str = ""  # the line before this one
    instruction: str = ""  # the user's change request
    current: dict | None = None  # the scene's current props and narration, when rewriting it
    words: tuple[int, int] | None = None  # a word range that overrides the computed one (a length fit)
    asset: str = ""  # the image or clip the scene must show
    unshown: list[str] = []  # media no earlier scene showed: the model picks among them
    exact: list[str] = []  # words the user quoted, used word for word

    @field_validator("exact")
    @classmethod
    def _trim(cls, v: list[str]) -> list[str]:
        return [q.strip() for q in v if q and q.strip()]

    @field_validator("words")
    @classmethod
    def _range(cls, v: tuple[int, int] | None) -> tuple[int, int] | None:
        if v and not 0 <= v[0] <= v[1]:
            raise ValueError(f"word range {v} must be 0 <= min <= max")
        return v

    @model_validator(mode="after")
    def _position(self) -> SceneJob:
        if self.index >= self.total:
            raise ValueError(f"scene {self.index + 1} is past the video's {self.total} scenes")
        return self

    @property
    def lib(self) -> str:
        """The library animation's name, or "" for a template."""
        return self.block_id.removeprefix(LIB) if self.block_id.startswith(LIB) else ""
