"""Chat message utilities."""

from __future__ import annotations

import re
from typing import Sequence

from langchain_core.messages import HumanMessage


def strip_think(text: str) -> str:
    """Drop a reasoning model's <think> block from its answer."""
    return re.sub(r"<think>[\s\S]*?</think>", "", text or "").strip()


def human_message(prompt: str, images: Sequence[str] = ()) -> HumanMessage:
    """A user message, with base64 JPEG images attached for vision models."""
    if not images:
        return HumanMessage(prompt)
    return HumanMessage(
        [{"type": "text", "text": prompt}, *({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b}"}} for b in images)]
    )
