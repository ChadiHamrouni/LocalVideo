"""Matching the project's own photos and clips to described shots (CLIP), spreading a video over the user's media
instead of repeating its best photo."""

from __future__ import annotations

from ..core import node
from ..core.jobs import check_cancel, log
from ..models.project import Asset
from . import see
from .helpers.images import load_image, video_frames

REUSE_PENALTY = 0.02  # CLIP similarities differ by a few hundredths between good and fair matches


def media_matches(pid: str, assets: list[Asset], descs: list[str]) -> tuple[list[dict], list[list[float]]]:
    """Candidates from the project's own media (a photo, or a moment of a clip at 20/50/80%) and how well each
    shows each shot description (CLIP cosine similarity), as (candidates, similarity[candidate][desc])."""
    items, images = [], []
    for a in assets:
        check_cancel()
        path = node.asset_path(pid, a["file"])
        try:
            if a["kind"] == "image":
                at, frames, length = [0.0], [load_image(path)], 0.0
            else:
                at = [0.2, 0.5, 0.8]
                frames, length = video_frames(path, at)
        except Exception as e:
            log(f"could not read {a['id']}: {e}", "warn", topic="film")
            continue
        for f, im in zip(at, frames):
            items.append({"asset": a["id"], "kind": a["kind"], "at": f * length, "length": length})
            images.append(im)
    if not images:
        return [], []
    return items, see.similarity(see.embed_images(images), descs)


def assign_media(wants: list[str], descs: list[str], items: list[dict], sims: list[list[float]]) -> list[int | None]:
    """Per shot (in film order), the candidate that best shows its description; each earlier use of the same
    asset costs a little, so a film spreads over the user's media instead of repeating its best photo."""
    if not items:
        return [None] * len(wants)
    uses: dict[str, int] = {}
    out: list[int | None] = []
    for w in wants:
        j = descs.index(w)
        k = max(range(len(items)), key=lambda k: sims[k][j] - REUSE_PENALTY * uses.get(items[k]["asset"], 0))
        uses[items[k]["asset"]] = uses.get(items[k]["asset"], 0) + 1
        out.append(k)
    return out
