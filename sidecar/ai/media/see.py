"""Fast visual judgment with a CLIP-family model (`ai.clip` in localreel.config.json): images and text share one embedding space,
so "which of my photos fits this shot?" or "is this frame a page of empty placeholder boxes?" is a few dot
products, ~180 ms per image on this laptop's CPU.

Two jobs: matching the project's own photos and clips to film shots, and screening rendered scene frames.
Judgments are yes/no *probes*: two opposing prompt sets, softmax between them, which is far more reliable
than ranking a frame against a list of unrelated labels. CLIP cannot read layout: whether text fits the
frame is measured by OCR (ocr.py), never asked of CLIP (calibrated: a "text cut off" probe scored intact
and cropped frames alike).
"""

from __future__ import annotations

import threading
from functools import lru_cache

from ..core.config import ai as ai_config

_CLIP = ai_config()["clip"]  # model, weights and CPU threads (localreel.config.json)
MODEL, PRETRAINED = _CLIP["model"], _CLIP["pretrained"]
_lock = threading.Lock()
_state: dict = {}

# name -> (positive prompts, negative prompts); a probe returns P(positive).
# Calibrated on 48 rendered scenes plus synthetic failures (white boxes pasted in, frames flattened to one color):
# placeholder > 0.5 on 0/48 good frames and 32/48 broken ones; blank catches every flat frame but also fires on
# sparse designs, so it only counts when OCR reads no text and the pixels are flat too (frames.py).
PROBES: dict[str, tuple[list[str], list[str]]] = {
    "placeholder": (
        ["a wireframe with empty white placeholder boxes", "a broken image icon on a web page", "empty white rectangles on a slide"],
        ["a finished polished video frame", "a clean motion graphics design", "a photo"],
    ),
    "blank": (
        ["a blank empty screen", "a plain solid color background with nothing on it"],
        ["a designed video frame with text and graphics", "a title card with large words", "a photo"],
    ),
}


def _load():
    with _lock:
        if not _state:
            import open_clip
            import torch

            torch.set_num_threads(int(_CLIP["threads"]))  # leaves room for MusicGen's worker process
            model, _, prep = open_clip.create_model_and_transforms(MODEL, pretrained=PRETRAINED)
            model.eval()
            _state.update(model=model, prep=prep, tok=open_clip.get_tokenizer(MODEL), torch=torch)
    return _state


def warm() -> None:
    _load()


@lru_cache(maxsize=512)
def _text(prompt: str):
    s = _load()
    with s["torch"].no_grad():
        f = s["model"].encode_text(s["tok"]([prompt]))
    return (f / f.norm(dim=-1, keepdim=True))[0]


def embed_images(images: list) -> "object":
    """PIL images -> normalized embeddings [n, d] (batched)."""
    s = _load()
    torch = s["torch"]
    with _lock, torch.no_grad():
        out = []
        for i in range(0, len(images), 16):
            x = torch.stack([s["prep"](im) for im in images[i : i + 16]])
            f = s["model"].encode_image(x)
            out.append(f / f.norm(dim=-1, keepdim=True))
    return torch.cat(out) if out else torch.zeros(0, 1)


def _probe(feats, pos: list[str], neg: list[str]):
    """P(positive) per image: best-matching positive vs best-matching negative prompt."""
    torch = _load()["torch"]
    P = torch.stack([_text(p) for p in pos])
    N = torch.stack([_text(n) for n in neg])
    sp = (feats @ P.T).max(dim=1).values
    sn = (feats @ N.T).max(dim=1).values
    return torch.sigmoid(100 * (sp - sn))  # CLIP's logit scale ~100


def probes(feats) -> list[dict]:
    """Per image: every PROBE as a probability."""
    out: list[dict] = [{} for _ in range(len(feats))]
    for name, (pos, neg) in PROBES.items():
        for o, v in zip(out, _probe(feats, pos, neg).tolist()):
            o[name] = v
    return out


def similarity(feats, texts: list[str]) -> list[list[float]]:
    """Cosine similarity [image][text]: how well each image shows each description."""
    torch = _load()["torch"]
    T = torch.stack([_text(t) for t in texts])
    return (feats @ T.T).tolist()
