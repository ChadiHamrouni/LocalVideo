"""Image and video-frame loading."""

from __future__ import annotations


def load_image(path: str):
    from PIL import Image

    return Image.open(path).convert("RGB")


def video_frames(path: str, fractions: list[float]) -> tuple[list, float]:
    """Frames at the given fractions of a video's length (PIL images), and its length in seconds."""
    import cv2
    from PIL import Image

    cap = cv2.VideoCapture(path)
    try:
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0) or 30.0
        out = []
        for f in fractions:
            cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, min(n - 1, int(n * f))))
            ok, bgr = cap.read()
            if ok:
                out.append(Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)))
        return out, n / fps
    finally:
        cap.release()


BLANK_STD = 10.0  # grayscale standard deviation (0-255) below which a frame is flat


def is_flat(im) -> bool:
    """A frame of (nearly) one color."""
    import numpy as np

    return float(np.asarray(im.convert("L"), dtype=np.float32).std()) < BLANK_STD


def contact_sheet(tiles: list[tuple[str, object]], width: int = 1536) -> str:
    """Labelled grid of stills (label, PIL image) as base64 JPEG, sized for a small vision model (~1.5 MP)."""
    import base64
    import io

    from PIL import Image, ImageDraw, ImageFont

    # No empty cells and a neutral canvas: the model judges everything it sees (seen: a one-scene check on a red
    # three-column sheet came back "clashing: red block" and the agent rebuilt a fine scene four times).
    # Each number sits in a band ABOVE its still, never on the picture (seen: a model asked to "remove the yellow 3
    # in the corner", taking the sheet's label for part of the video).
    cols = min(len(tiles), 3 if len(tiles) <= 9 else 4)
    tw = (width - 8 * (cols - 1)) // cols
    th = tw * 9 // 16
    font = ImageFont.load_default(size=max(18, tw // 14))
    band = font.size + 12
    rows = -(-len(tiles) // cols)
    out = Image.new("RGB", (cols * tw + 8 * (cols - 1), rows * (th + band) + 8 * (rows - 1)), "#808080")
    d = ImageDraw.Draw(out)
    for k, (label, im) in enumerate(tiles):
        x, y = (k % cols) * (tw + 8), (k // cols) * (th + band + 8)
        d.rectangle([x, y, x + tw - 1, y + band - 1], fill="#000")
        d.text((x + 8, y + 5), f"scene {label}", fill="#ffde59", font=font)
        out.paste(im.convert("RGB").resize((tw, th)), (x, y + band))
    if len(tiles) == 1:  # one still needs no label (seen: an agent kept trying to remove "the scene 12 overlay")
        out = out.crop((0, band, tw, band + th))
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=84)
    return base64.b64encode(buf.getvalue()).decode()
