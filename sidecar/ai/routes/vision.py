"""AI service endpoints that look at pictures: frame review (OCR + CLIP), the vision model's captions and QA,
the contact-sheet look, and CLIP vectors."""

from fastapi import APIRouter

from ..media import vision
from ..media.review import FrameReviewer
from ..models.api import ClipReq, DescribeReq, FramesReq, LookReq, ReviewReq

router = APIRouter()


@router.post("/vision/review")
def vision_review(req: ReviewReq):
    return vision.review_frame(req.image, req.message)


@router.post("/vision/describe")
def vision_describe(req: DescribeReq):
    return vision.describe(req.image, req.product)


@router.post("/frames/review")
def frames_review(req: FramesReq):
    """OCR + CLIP judgments on frames Node sampled from rendered scenes (no language model)."""
    return {"scenes": FrameReviewer().review([s.model_dump() for s in req.scenes])}


@router.post("/look")
def look_video(req: LookReq):
    """A contact sheet of the video (or some scenes) and one vision call's verdict per scene (media/look.py)."""
    from ..media.look import VideoLook

    r = VideoLook(req.projectId).look(req.scenes or None, [f.model_dump() for f in req.frames] if req.frames is not None else None)
    return {k: r[k] for k in ("verdicts", "overall", "text")}


@router.post("/clip/embed")
def clip_embed(req: ClipReq):
    """CLIP vectors (unit length): texts and image files in one space, for matching ideas to what a viewer sees."""
    from ..media import see
    from ..media.helpers.images import load_image

    t = [see._text(x).tolist() for x in req.texts]
    i = see.embed_images([load_image(f) for f in req.images]).tolist() if req.images else []
    return {"texts": t, "images": i}
