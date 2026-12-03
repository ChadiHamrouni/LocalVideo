"""What the language model fills in: schemas for structured output (constrained decoding, then validated).
The field descriptions are part of the prompt: the model reads them."""

from typing import Literal

from pydantic import BaseModel, Field


# ---------------------------------------------------------------- director (agents/director.py)
class BriefOut(BaseModel):
    product: str = Field(min_length=1, max_length=40, description="the product's or subject's name exactly as written; if none is given, a 1-4 word title for the video")
    description: str = Field(min_length=10, max_length=240, description="one or two sentences: what the video is about and who it is for")
    features: list[str] = Field(max_length=12, description="the main concrete facts stated in the text (each under 90 characters)")
    audience: str = Field(max_length=60, description="who it is for, or empty")
    tone: str = Field(max_length=40, description="tone of voice that fits, e.g. calm, playful, urgent")
    cta: str = Field(max_length=60, description="what the text asks the video's VIEWERS to do (sign up, donate, visit a site), copied word for word; never the request to make the video itself; empty if the text gives none")
    url: str = Field(max_length=80, description="a web address written in the text, or empty")


class DirectionOut(BaseModel):
    kind: str = Field(max_length=40, description="what kind of video this is, in a few words (e.g. a playful explainer, a product launch, a recipe tutorial)")
    asked: str = Field(max_length=240, description="what the request itself says about how the video should go (how to open, what to show, how to end), or empty")
    direction: str = Field(
        min_length=20, max_length=400,
        description="2-4 sentences: how this video opens, the order of its parts, its pacing and mood, and how it ends; everything in 'asked' included",
    )


# ---------------------------------------------------------------- vision (media/vision.py)
class FrameReview(BaseModel):
    text_cut_off: bool = Field(description="is any text clipped by the frame edge or truncated?")
    overlapping: bool = Field(description="do any text or cards overlap each other?")
    hard_to_read: bool = Field(description="is any text low-contrast or too small to read?")
    mostly_empty: bool = Field(description="is the frame mostly empty or blank?")
    on_message: bool = Field(description="does the frame visually support the intended message?")
    note: str = Field(max_length=140, description="one short note on the most important problem, or empty")


class Caption(BaseModel):
    category: Literal["screenshot", "ui", "photo", "logo", "diagram", "chart", "other"]
    caption: str = Field(max_length=180)
