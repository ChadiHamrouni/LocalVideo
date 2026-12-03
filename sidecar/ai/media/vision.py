"""Vision-language model calls: captions for imported images, and yes/no QA of the few scene frames the fast
checks (OCR, CLIP, pixels) flagged: never every frame, a VLM call costs seconds on a laptop."""

from __future__ import annotations

from .. import prompts
from ..core.llm import structured
from ..models.llm import Caption, FrameReview


def review_frame(image_b64: str, message: str) -> dict:
    return structured(
        "vision",
        task="review",
        system=prompts.line("vision_review_system"),
        prompt=prompts.line("vision_review_ask", message=message),
        images=[image_b64],
        schema=FrameReview,
    )


def describe(image_b64: str, product: str) -> dict:
    return structured(
        "vision",
        task="describe",
        system=prompts.line("vision_describe_system"),
        prompt=prompts.line("vision_describe_ask", product=product),
        images=[image_b64],
        schema=Caption,
    )
