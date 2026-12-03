"""HTTP response handling for the Node backend client."""

from __future__ import annotations

from typing import Any

import httpx


class NodeError(RuntimeError):
    pass


def json_or_raise(r: httpx.Response) -> Any:
    """The response's JSON, or a NodeError with the backend's error message."""
    if r.status_code >= 400:
        try:
            msg = r.json().get("error", r.text)
        except Exception:
            msg = r.text
        raise NodeError(f"{r.request.method} {r.request.url.path}: {msg}")
    return r.json()
