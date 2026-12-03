"""The look check's contact sheet: the vision model judges everything on it, so it has no empty cells and no
colored canvas (a one-scene check on a red three-column sheet came back "clashing: red block")."""
import base64
import io

from PIL import Image

from ai.media.helpers.images import contact_sheet as sheet


def _decode(b64: str) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")


def test_one_scene_fills_the_sheet():
    tile = Image.new("RGB", (160, 90), "#204060")
    im = _decode(sheet([("1", tile)], width=600))
    assert im.size == (600, 600 * 9 // 16)  # one cell, no label, no empty neighbours


def test_label_is_above_the_still_not_on_it():
    tile = Image.new("RGB", (160, 90), "#204060")
    im = _decode(sheet([("1", tile), ("2", tile)], width=600))
    r, g, b = im.getpixel((20, im.height - 20))  # bottom of the first still: untouched picture
    assert im.getpixel((20, 4)) != (r, g, b)  # the label band above it
    assert abs(r - 0x20) < 12 and abs(g - 0x40) < 12 and abs(b - 0x60) < 12


def test_canvas_between_tiles_is_neutral():
    tiles = [(str(i), Image.new("RGB", (160, 90), "#204060")) for i in range(1, 6)]
    im = _decode(sheet(tiles, width=600))
    r, g, b = im.getpixel((im.width - 2, im.height - 2))  # the empty last cell of a 3x2 grid
    assert abs(r - g) < 12 and abs(g - b) < 12  # gray, not a color the model could read as part of the video
