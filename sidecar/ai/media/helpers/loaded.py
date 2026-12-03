"""Models loaded once on first use and kept for the life of the process (speech engines, voices, VAD)."""

import threading
import time
from typing import Callable

_lock = threading.Lock()
_cache: dict[str, object] = {}


def cached(key: str, factory: Callable[[], object]):
    with _lock:
        if key not in _cache:
            t = time.time()
            _cache[key] = factory()
            print(f"[speech] loaded {key} in {time.time() - t:.1f}s", flush=True)
        return _cache[key]


def loaded() -> list[str]:
    return sorted(_cache.keys())
