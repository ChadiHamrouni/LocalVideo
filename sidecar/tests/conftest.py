"""Unit tests for the deterministic parts of the AI service (no models, no network, no backend).

Run from sidecar/:  uv run pytest
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
