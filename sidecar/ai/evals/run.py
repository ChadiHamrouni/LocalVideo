"""Evals for model behaviour. Each suite runs the real prompt and model on fixed cases and scores them.

    uv run python app.py eval                 # all suites
    uv run python app.py eval tool_routing

tool_routing: does the agent pick the right tool for common requests? The tools are bound to the model
but never executed (no project is changed); the first tool call is compared with the expected ones
("__answer__" means a plain answer without a tool call is also right). Needs Ollama and the Node backend (the
tools' transition and frame choices come from its /api/internal/vocab); uses the backend's model settings.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage

from .. import prompts
from ..core.llm import chat_model
from ..tools import build_tools
from ..tools.run import Run

HERE = Path(__file__).parent
CATALOG = [
    {"id": i, "name": n}
    for i, n in [("shot", "Cinematic shot"), ("type", "Kinetic type"), ("collage", "Collage"), ("statement", "Big statement"), ("feature-grid", "Feature grid"),
                 ("flow-diagram", "Flow diagram"), ("photo", "Photo"), ("cta-outro", "Call to action")]
]
STATE = """Project "Scorpion": 6 scenes, about 30s long (target 30s), format 16:9.
Colors: red (#ef4444). Music: on at 55%. Voice-over: on (jean at 0.9x).
Facts: A new supercar.
Scenes:
1. [hook, Cinematic shot, 2s] on screen: "" | voice-over: "Silence before the roar."
2. [feature, Cinematic shot, 2s] on screen: "" | voice-over: ""
3. [feature, Kinetic type, 2s] on screen: "Unleashed." | voice-over: ""
4. [feature, Cinematic shot, 3s] on screen: "" | voice-over: "Every curve demands respect."
5. [feature, Collage, 3s] on screen: "" | voice-over: ""
6. [cta, Kinetic type, 4s] on screen: "SCORPION" | voice-over: "Scorpion."
"""


def _settings() -> dict:
    try:
        from ..core import node

        return node.settings()
    except Exception:
        from ..core.config import defaults

        return defaults()  # the backend isn't running: the config's own defaults


def tool_routing() -> dict:
    cases = json.loads((HERE / "cases" / "tool_routing.json").read_text(encoding="utf-8"))
    from ..core.config import speech

    tools = build_tools(Run("eval"), CATALOG, [v for v, _ in speech()["tts"]["pocket-tts"]["voices"]])
    model = chat_model("planner", _settings()).bind_tools(tools)
    system = prompts.render("agent", state=STATE)
    rows, passed = [], 0
    for c in cases:
        t0 = time.time()
        out = model.invoke([SystemMessage(system), HumanMessage(c["message"])])
        got = out.tool_calls[0]["name"] if out.tool_calls else "__answer__"
        ok = got in c["expect"]
        passed += ok
        rows.append({"message": c["message"], "expect": c["expect"], "got": got, "ok": ok, "ms": int((time.time() - t0) * 1000)})
        print(f"{'PASS' if ok else 'FAIL'}  {c['message'][:55]:55s} -> {got}" + ("" if ok else f"   (expected {', '.join(c['expect'])})"), flush=True)
    return {"suite": "tool_routing", "passed": passed, "total": len(cases), "accuracy": round(passed / max(1, len(cases)), 3), "cases": rows}


SUITES = {"tool_routing": tool_routing}


def main(names: list[str]) -> None:
    results = []
    for name in names or list(SUITES):
        print(f"== {name}", flush=True)
        r = SUITES[name]()
        print(f"   {r['passed']}/{r['total']} ({r['accuracy']:.0%})\n", flush=True)
        results.append(r)
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    path = out / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"saved {path}")

