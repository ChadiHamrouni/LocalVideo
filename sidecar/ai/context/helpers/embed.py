"""Text embeddings via Ollama (model: localreel.config.json `ai.embedding`) with a cache kept by Node (the AI
service writes no files)."""

from __future__ import annotations

import hashlib
import threading
import time

from langchain_ollama import OllamaEmbeddings

from ...core.config import ai as ai_config

from ...core import node

MODEL = ai_config()["embedding"]["model"]
_cache: dict[str, list[float]] | None = None
_lock = threading.Lock()


def _key(text: str) -> str:
    return hashlib.sha1(f"{MODEL}|{text}".encode()).hexdigest()[:20]


def unit(v: list[float], dims: int | None = None, digits: int = 6) -> list[float]:
    """v (or its first `dims` values: nomic-embed-text v1.5 is trained so a prefix still works) at unit length."""
    v = v[:dims] if dims else v
    n = sum(x * x for x in v) ** 0.5 or 1.0
    return [round(x / n, digits) for x in v]


def embed_fresh(texts: list[str]) -> list[list[float]]:
    """Raw vectors from Ollama, in batches, without the cache (for callers that keep their own)."""
    model = OllamaEmbeddings(model=MODEL, base_url=node.settings()["ollamaUrl"])
    out: list[list[float]] = []
    for i in range(0, len(texts), 64):
        batch = texts[i : i + 64]
        for attempt in range(4):  # Ollama's embed runner sometimes restarts mid-run
            try:
                out += model.embed_documents(batch)
                break
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(2)
    return out


def embed(texts: list[str]) -> list[list[float]]:
    """Unit-length vectors for texts, cached by text."""
    global _cache
    with _lock:
        if _cache is None:
            try:
                _cache = node.get("/api/internal/ai-cache/embeddings") or {}
            except Exception:
                _cache = {}
        todo = list(dict.fromkeys(t for t in texts if _key(t) not in _cache))
        if todo:
            for t, v in zip(todo, embed_fresh(todo)):
                _cache[_key(t)] = unit(v)
            try:
                node.put("/api/internal/ai-cache/embeddings", _cache)
            except Exception:
                pass  # the vectors still serve this process
        return [_cache[_key(t)] for t in texts]


def dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))
