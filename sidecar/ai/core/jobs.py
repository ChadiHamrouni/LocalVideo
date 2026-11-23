"""Long-running AI jobs streamed to Node as NDJSON: progress, logs, then one result (or error).

A job runs in its own thread. Code anywhere below it reports through `progress()` / `log()` and checks
`check_cancel()`; the current job is found through a context variable, which LangChain propagates into
the threads it uses for tool calls.
"""

from __future__ import annotations

import contextvars
import json
import queue
import threading
import traceback
from typing import Any, Callable

from fastapi.responses import StreamingResponse


class Cancelled(Exception):
    pass


class Job:
    def __init__(self, name: str, project_id: str):
        self.name = name
        self.project_id = project_id
        self.events: queue.Queue = queue.Queue()
        self.cancelled = threading.Event()

    def put(self, ev: dict | None) -> None:
        self.events.put(ev)


_current: contextvars.ContextVar[Job | None] = contextvars.ContextVar("job", default=None)
_active: dict[str, Job] = {}


def current() -> Job | None:
    return _current.get()


def check_cancel() -> None:
    j = _current.get()
    if j and j.cancelled.is_set():
        raise Cancelled("cancelled")


def progress(message: str, value: float, topic: str | None = None) -> None:
    j = _current.get()
    if j:
        j.put({"type": "progress", "topic": topic or j.name, "message": message, "progress": max(0.0, min(1.0, value))})
    check_cancel()


def log(message: str, level: str = "info", topic: str | None = None) -> None:
    j = _current.get()
    try:  # logging must never fail a job (video titles can hold characters the console can't encode)
        print(f"[{topic or (j.name if j else 'ai')}] {message}", flush=True)
    except Exception:
        pass
    if j:
        j.put({"type": "log", "topic": topic or j.name, "message": message, "level": level})


def cancel(project_id: str) -> bool:
    j = _active.get(project_id)
    if j:
        j.cancelled.set()
    return bool(j)


def stream(name: str, project_id: str, fn: Callable[[], Any]) -> StreamingResponse:
    job = Job(name, project_id)
    _active[project_id] = job

    def run() -> None:
        _current.set(job)
        try:
            job.put({"type": "result", "data": fn()})
        except Cancelled:
            job.put({"type": "error", "message": "cancelled"})
        except Exception as e:  # reported to Node, which shows it in the UI
            traceback.print_exc()
            job.put({"type": "error", "message": str(e) or e.__class__.__name__})
        finally:
            job.put(None)

    thread = threading.Thread(target=contextvars.copy_context().run, args=(run,), daemon=True, name=f"job-{name}-{project_id}")

    def lines():
        thread.start()
        try:
            while True:
                try:
                    ev = job.events.get(timeout=10)
                except queue.Empty:
                    yield "\n"  # heartbeat keeps the connection alive during long model calls
                    continue
                if ev is None:
                    break
                yield json.dumps(ev, ensure_ascii=False) + "\n"
        finally:
            job.cancelled.set()  # client gone (or done): stop at the next checkpoint
            if _active.get(project_id) is job:
                del _active[project_id]

    return StreamingResponse(lines(), media_type="application/x-ndjson")
