"""Unit tests for the deterministic parts of the AI service (no models, no network, no backend).

Run from sidecar/:  uv run pytest
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import json

import pytest

# The backend's vocabularies (ai/context/vocab.py) without a backend: Node's GET /api/internal/vocab, saved.
# Refresh after changing a table in src/backend: curl -s localhost:8790/api/internal/vocab > tests/fixtures/vocab.json
VOCAB = json.loads((Path(__file__).parent / "fixtures" / "vocab.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def backend_vocab(monkeypatch):
    from ai.context import vocab

    monkeypatch.setattr(vocab, "_vocab", lambda: VOCAB)
