"""LocalReel AI service (FastAPI). Run: uv run uvicorn ai.server:app --host 127.0.0.1 --port 8766

Short calls return JSON. Long jobs (storyboard, edits, chat) stream NDJSON progress to Node; see jobs.py.
Endpoints are sync on purpose: FastAPI runs them in a thread pool, so a job that calls back into Node
(which may call /vision/review here) never blocks other requests.
"""

from __future__ import annotations

import importlib.metadata
import time
from typing import Optional

import sys

from fastapi import FastAPI

# The Windows console defaults to a legacy code page; titles and captions are Unicode.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass
from pydantic import BaseModel

from .agents import chat as agent
from .agents import director
from .core import jobs
from .core.llm import structured
from .media import vision

app = FastAPI(title="LocalReel AI")


@app.get("/health")
def health():
    return {"ok": True, "langchain": importlib.metadata.version("langchain")}


class BriefReq(BaseModel):
    prompt: str
    durationSec: int = 30


@app.post("/brief")
def brief(req: BriefReq):
    return director.brief_from_prompt(req.prompt)


class RoleReq(BaseModel):
    role: str


class Tagline(BaseModel):
    tagline: str
    confidence: int


@app.post("/test-role")
def test_role(req: RoleReq):
    t0 = time.time()
    out = structured(
        req.role,
        task=f"test:{req.role}",
        system="Answer with JSON only.",
        prompt='Write a 4-word tagline for a coffee shop called "Byte Brew", and rate your confidence 1-5.',
        schema=Tagline,
    )
    return {"ms": int((time.time() - t0) * 1000), "output": out}


class ReviewReq(BaseModel):
    image: str
    message: str


@app.post("/vision/review")
def vision_review(req: ReviewReq):
    return vision.review_frame(req.image, req.message)


class DescribeReq(BaseModel):
    image: str
    product: str = ""


@app.post("/vision/describe")
def vision_describe(req: DescribeReq):
    return vision.describe(req.image, req.product)


class JobReq(BaseModel):
    projectId: str
    sceneId: Optional[str] = None
    instruction: Optional[str] = None
    block: Optional[str] = None


@app.post("/jobs/{name}")
def run_job(name: str, req: JobReq):
    pid = req.projectId
    fns = {
        "storyboard": lambda: _brief_result(director.storyboard(pid)),
        "edit": lambda: _brief_result(director.edit_scene(pid, req.sceneId or "", req.instruction or "")),
        "regenerate": lambda: _brief_result(director.regenerate_scene(pid, req.sceneId or "", req.block)),
        "autofix": lambda: _brief_result(director.autofix_scene(pid, req.sceneId or "")),
        "chat": lambda: agent.chat(pid),
    }
    if name not in fns:
        from fastapi import HTTPException

        raise HTTPException(404, f"unknown job {name}")
    return jobs.stream(name, pid, fns[name])


def _brief_result(p: dict) -> dict:
    return {"scenes": len(p.get("scenes", []))}


@app.post("/cancel/{project_id}")
def cancel(project_id: str):
    return {"cancelled": jobs.cancel(project_id)}
