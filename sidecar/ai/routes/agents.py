"""AI service endpoints for the agents: the brief, long jobs (storyboard, edits, chat) and cancelling them.

Long jobs stream NDJSON progress to Node (core/jobs.py). Endpoints are sync on purpose: FastAPI runs them in a thread
pool, so a job that calls back into Node (which may call /vision/review here) never blocks other requests.
"""

import importlib.metadata

from fastapi import APIRouter, HTTPException

from ..agents import chat as agent
from ..agents import brief as briefing
from ..agents.director import Director
from ..agents.writer import SceneWriter
from ..context import templates
from ..context.helpers import embed
from ..core import jobs
from ..models.api import BriefReq, JobReq
from ..models.project import Project

router = APIRouter()


@router.get("/health")
def health():
    # `models`: Ollama models this service calls besides the roles' (so the app can say which to pull).
    return {"ok": True, "langchain": importlib.metadata.version("langchain"), "models": [embed.MODEL]}


@router.post("/brief")
def brief(req: BriefReq):
    b = briefing.brief_from_prompt(req.prompt)
    return {**b, "theme": briefing.style_from_brief(b, req.prompt)}


@router.post("/templates")
def template_meaning():
    """What each built-in template is for (prompts/templates.json): the editor groups its template list by purpose."""
    return {k: {"purposes": v.get("purposes", []), "description": v.get("description", "")} for k, v in templates.meanings().items()}


def _scene_count(p: Project) -> dict:
    return {"scenes": len(p.get("scenes", []))}


@router.post("/jobs/{name}")
def run_job(name: str, req: JobReq):
    pid = req.projectId
    fns = {
        "storyboard": lambda: _scene_count(Director(pid).storyboard()),
        "edit": lambda: _scene_count(SceneWriter.of(pid).edit(req.sceneId or "", req.instruction or "")),
        "regenerate": lambda: _scene_count(Director(pid).regenerate(req.sceneId or "", req.block)),
        "autofix": lambda: _scene_count(SceneWriter.of(pid).autofix(req.sceneId or "")),
        "chat": lambda: agent.chat(pid),
    }
    if name not in fns:
        raise HTTPException(404, f"unknown job {name}")
    return jobs.stream(name, pid, fns[name])


@router.post("/cancel/{project_id}")
def cancel(project_id: str):
    return {"cancelled": jobs.cancel(project_id)}
