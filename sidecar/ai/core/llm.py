"""LangChain chat models per role, and schema-constrained generation with validate-and-retry.

Small local models are reliable when the output is constrained by a JSON Schema (Ollama `format`),
then checked by code, and retried with the *specific* errors when a check fails.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Callable, Sequence

import jsonschema
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from ..core import node
from ..core.jobs import check_cancel, log

# Ollama reloads a model whenever num_ctx changes, so every call to the same model uses one context
# size (the largest any role asks for, and at least enough for the agent's tools + history).
CTX_FLOOR = 8192

Check = Callable[[Any], tuple[Any, list[str]]]


def chat_model(role: str, settings: dict | None = None) -> BaseChatModel:
    s = settings or node.settings()
    r = s["roles"][role]
    if r["provider"] == "openai":
        return ChatOpenAI(
            model=r["model"],
            base_url=r.get("baseUrl") or "http://127.0.0.1:8080/v1",
            api_key=r.get("apiKey") or "not-needed",
            temperature=r["temperature"],
        )
    num_ctx = max([CTX_FLOOR] + [x["numCtx"] for x in s["roles"].values() if x["provider"] == "ollama" and x["model"] == r["model"]])
    return ChatOllama(
        model=r["model"],
        base_url=s["ollamaUrl"],
        temperature=r["temperature"],
        num_ctx=num_ctx,
        keep_alive=r["keepAlive"],
        reasoning=bool(r.get("think")),
    )


def model_name(role: str, settings: dict | None = None) -> str:
    return (settings or node.settings())["roles"][role]["model"]


def strip_think(text: str) -> str:
    return re.sub(r"<think>[\s\S]*?</think>", "", text or "").strip()


def _human(prompt: str, images: Sequence[str]) -> HumanMessage:
    if not images:
        return HumanMessage(prompt)
    return HumanMessage(
        [{"type": "text", "text": prompt}, *({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b}"}} for b in images)]
    )


def structured(
    role: str,
    *,
    task: str,
    system: str,
    prompt: str,
    schema: dict | type[BaseModel],
    check: Check | None = None,
    examples: Sequence[tuple[str, Any]] = (),
    images: Sequence[str] = (),
) -> Any:
    """One schema-constrained call. `check(value) -> (value, errors)` repairs and validates; errors are
    sent back to the model on retry. Returns a dict (or the pydantic model dumped to a dict)."""
    s = node.settings()
    model = chat_model(role, s)
    runnable = model.with_structured_output(schema, method="json_schema", include_raw=True)
    messages: list[BaseMessage] = [SystemMessage(system)]
    for u, a in examples:
        messages += [HumanMessage(u), AIMessage(json.dumps(a, ensure_ascii=False))]
    messages.append(_human(prompt, images))

    attempts = int(s["llm"]["maxRetries"]) + 1
    last: list[str] = []
    for attempt in range(1, attempts + 1):
        check_cancel()
        t0 = time.time()
        out = runnable.invoke(messages)
        raw: AIMessage = out["raw"]
        tok = (raw.usage_metadata or {}).get("output_tokens")
        log(f"{task} via {model_name(role, s)} attempt {attempt}: {int((time.time() - t0) * 1000)}ms" + (f", {tok} tok" if tok else ""), topic="llm")
        errors: list[str] = []
        value: Any = None
        if out.get("parsing_error") or out.get("parsed") is None:
            errors = [f"Output was not valid JSON for the schema ({str(out.get('parsing_error'))[:200]})."]
        else:
            parsed = out["parsed"]
            value = parsed.model_dump() if isinstance(parsed, BaseModel) else parsed
            if isinstance(schema, dict):
                errors = [f"{'.'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in list(jsonschema.Draft7Validator(schema).iter_errors(value))[:6]]
            if not errors and check:
                value, errors = check(value)
        if not errors:
            return value
        last = errors
        log(f"{task}: rejected ({'; '.join(errors)}) output: {strip_think(str(raw.content))[:300]}", "warn", topic="llm")
        messages += [AIMessage(str(raw.content)), HumanMessage("Your answer has these problems:\n- " + "\n- ".join(errors) + "\nReturn the corrected JSON only.")]
    raise RuntimeError(f"{task}: model output failed validation after {attempts} attempts: {'; '.join(last)}")
