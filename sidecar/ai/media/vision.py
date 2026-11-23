"""Vision calls: yes/no frame QA (far more reliable from a small VLM than open critique) and captions."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ..core.llm import structured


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


class PhotoCheck(BaseModel):
    shows: str = Field(max_length=140, description="one concrete sentence: what the image shows")
    real_photo: bool = Field(description="is it a real photograph (not a cartoon, drawing, render, screenshot or collage)?")
    matches_request: bool = Field(description="does it clearly show what was asked for?")
    text_or_logos: bool = Field(description="is there a watermark, caption, hashtag or text overlaid on the image? (badges or logos physically on the subject do not count)")


class FrameCheck(BaseModel):
    shows: str = Field(max_length=140, description="one concrete sentence: what this video frame shows")
    matches_request: bool = Field(description="does the frame clearly show what was asked for?")
    real_footage: bool = Field(description="is it real camera footage (not a slideshow, screen recording, game, cartoon or title card)?")
    sharp: bool = Field(description="is the frame reasonably sharp and well lit (not blurry, smeared, pixelated or dark)?")
    text_overlay: bool = Field(description="is there large text, subtitles, a watermark or a channel logo over the picture?")
    unsafe: bool = Field(description="does it show weapons, violence, fighting, masked people, injuries, crime, accidents or anything disturbing?")
    plate_text: bool = Field(description="can you read a license plate, a dealer name or a company name on the car or in the scene?")


def judge_frame(image_b64: str, wanted: str) -> dict:
    """Yes/no checks on an actual frame of a downloaded clip (thumbnails and titles can't be trusted)."""
    return structured(
        "vision",
        task="frame-check",
        system="You check video frames before they go into a product film. Look carefully and answer each question honestly. JSON only.",
        prompt=f'The editor asked for footage of: "{wanted}". Describe this frame and answer the questions.',
        images=[image_b64],
        schema=FrameCheck,
    )


def judge_photo(image_b64: str, wanted: str) -> dict:
    """Yes/no checks for a stock-photo candidate (small VLMs answer these far more reliably than 'is it good?')."""
    return structured(
        "vision",
        task="photo-check",
        system="You check candidate photos for a product video. Look carefully and answer each question honestly. JSON only.",
        prompt=f'The editor asked for a photo of: "{wanted}". Describe the image and answer the questions.',
        images=[image_b64],
        schema=PhotoCheck,
    )


def review_frame(image_b64: str, message: str) -> dict:
    return structured(
        "vision",
        task="review",
        system="You are a strict video QA reviewer. Look at the frame and answer each yes/no question honestly. JSON only.",
        prompt=f'This is a frame from a product video scene. Intended message: "{message}". Answer the questions about this frame.',
        images=[image_b64],
        schema=FrameReview,
    )


def describe(image_b64: str, product: str) -> dict:
    return structured(
        "vision",
        task="describe",
        system="You describe images for a video editor. JSON only.",
        prompt=f"Describe this image in one concrete sentence a video editor can use (what screen or object, key visible text). Product context: {product}.",
        images=[image_b64],
        schema=Caption,
    )
