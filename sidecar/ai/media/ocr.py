"""Text on rendered frames with RapidOCR (PaddleOCR's PP-OCRv6 small detector and recognizer as ONNX, on CPU).

Measured on 48 rendered scenes at 640 px: ~185 ms per frame with 6 threads. All 20 threads was slower (590 ms:
they contend), and the default settings (upscaling to a 736 px short side, plus an angle classifier that slides
never need) took 1.5 s. Text boxes touching the frame edge: 1/48 intact frames, 33/48 frames cropped on purpose.
"""

from __future__ import annotations

import threading

from ..core.config import ai as ai_config

_lock = threading.Lock()
_state: dict = {}

PARAMS = {
    "Global.use_cls": False,
    "Global.log_level": "error",
    "Det.limit_type": "max",
    "Det.limit_side_len": int(ai_config()["ocr"]["maxSide"]),
    "EngineConfig.onnxruntime.intra_op_num_threads": int(ai_config()["ocr"]["threads"]),
}


def _engine():
    with _lock:
        if "ocr" not in _state:
            from rapidocr import RapidOCR

            _state["ocr"] = RapidOCR(params=PARAMS)
    return _state["ocr"]


def read(image) -> list[dict]:
    """Text lines in a PIL image: {"text", "score", "box": (x0, y0, x1, y1) as fractions of the frame}."""
    import numpy as np

    a = np.asarray(image.convert("RGB"))[:, :, ::-1].copy()  # RGB -> BGR
    h, w = a.shape[:2]
    eng = _engine()
    with _lock:
        r = eng(a)
    if r.boxes is None:
        return []
    out = []
    for b, t, s in zip(r.boxes, r.txts or [], r.scores or []):
        xs, ys = b[:, 0], b[:, 1]
        out.append({"text": str(t), "score": float(s), "box": (float(xs.min()) / w, float(ys.min()) / h, float(xs.max()) / w, float(ys.max()) / h)})
    return out
