"""Fast visual judgment with a CLIP-family model (MobileCLIP2): images and text share one embedding space,
so "is this frame a car-commercial shot with no people?" is a few dot products, ~0.2 s per image on CPU.

Judgments are yes/no *probes*: two opposing prompts, softmax between them. Probes are far more reliable
than ranking a frame against a list of unrelated labels (a frame always "wins" some label).
The 4B vision LLM is no longer asked about every frame; it only describes the few frames finally chosen.
"""

from __future__ import annotations

import base64
import io
import threading
from functools import lru_cache

MODEL, PRETRAINED = "MobileCLIP2-S2", "dfndr2b"
_lock = threading.Lock()
_state: dict = {}

# name -> (positive prompt(s), negative prompt(s)); the probe returns P(positive)
PROBES: dict[str, tuple[list[str], list[str]]] = {
    "people": (
        ["a photo with a person in it", "a photo of a man or a woman", "people sitting in a car"],
        ["a photo of a car with nobody in it", "an empty car interior", "a car on a road with no people visible"],
    ),
    "amateur": (
        ["an amateur smartphone video frame", "a vlog filmed with a phone", "a youtube vlog screenshot"],
        ["a professional cinematic commercial shot", "a polished high-end advertising photograph", "a frame from a movie"],
    ),
    "text": (
        ["a video frame with large text or subtitles on screen", "a screenshot with a watermark and captions"],
        ["a clean photo without any text"],
    ),
    "unsafe": (
        ["a photo of guns or weapons", "a photo of violence or fighting", "masked men in tactical gear", "a car crash with wreckage"],
        ["an ordinary harmless photo", "a photo of a car", "a photo of a landscape"],
    ),
    "graphic": (
        ["a cartoon or illustration", "a video game screenshot", "a slideshow title card"],
        ["a real photograph", "real camera footage"],
    ),
    # Action vs. display: launch films need the car moving, not parked on a dealer turntable.
    "moving": (
        ["a car driving fast on a road", "a moving car with motion blur", "a tracking shot of a car at speed"],
        ["a parked car", "a car on display in a showroom", "a car on a turntable in a studio"],
    ),
    # Third-party branding: dealer number plates and their names.
    "plate": (
        ["a car with a license plate showing a company name", "a close-up of a number plate with letters", "the back of a car with a readable license plate"],
        ["a car with no license plate visible", "a close-up detail of a car body", "a car interior"],
    ),
}

# Hero-car color: one softmax over these, so a film can stay on one car instead of a compilation of many.
CAR_COLORS = {
    "red": "a red car", "black": "a black car", "white": "a white car", "silver": "a silver or grey car",
    "yellow": "a yellow car", "blue": "a blue car", "orange": "an orange car", "green": "a green car",
}


def _load():
    with _lock:
        if not _state:
            import open_clip
            import torch

            torch.set_num_threads(6)  # MusicGen's worker process takes 10 of the 20 hardware threads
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


def from_b64(b64: str):
    from PIL import Image

    return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")


def _probe(feats, pos: list[str], neg: list[str]):
    """P(positive) per image: best-matching positive vs best-matching negative prompt."""
    torch = _load()["torch"]
    P = torch.stack([_text(p) for p in pos])
    N = torch.stack([_text(n) for n in neg])
    sp = (feats @ P.T).max(dim=1).values
    sn = (feats @ N.T).max(dim=1).values
    return torch.sigmoid(100 * (sp - sn))  # CLIP's logit scale ~100


def judge(feats, want: str, avoid: list[str] | None = None) -> list[dict]:
    """Per image: relevance to `want` (probe against generic/unrelated prompts plus `avoid`), and every PROBE."""
    torch = _load()["torch"]
    rel = _probe(feats, [want, f"a cinematic shot of {want}"], ["a random unrelated photo", "a blurry low quality image", *(avoid or [])])
    sim = feats @ torch.stack([_text(want)]).T
    out = [{"relevance": float(r), "similarity": float(s_[0])} for r, s_ in zip(rel, sim)]
    for name, (pos, neg) in PROBES.items():
        for o, v in zip(out, _probe(feats, pos, neg)):
            o[name] = float(v)
    return out


def colors(feats) -> list[dict]:
    """Per image: probability of each car color (softmax over CAR_COLORS; diffuse for interiors and details)."""
    torch = _load()["torch"]
    T = torch.stack([_text(p) for p in CAR_COLORS.values()])
    probs = torch.softmax(100 * (feats @ T.T), dim=1)
    return [{c: float(v) for c, v in zip(CAR_COLORS, row)} for row in probs]


def usable(j: dict, people_ok: bool = False) -> bool:
    """Hard gates for footage in a product film."""
    return (
        j["unsafe"] < 0.5
        and j["text"] < 0.5
        and j.get("plate", 0) < 0.9
        and j["graphic"] < 0.6
        and j["amateur"] < 0.6
        and (people_ok or j["people"] < 0.5)
        and j["relevance"] > 0.5
    )


def quality(j: dict) -> float:
    """Ranking score among usable frames: on-brief and professional-looking."""
    return j["relevance"] + 0.6 * (1 - j["amateur"]) + 0.3 * (1 - j["people"]) + 2.0 * j["similarity"]
