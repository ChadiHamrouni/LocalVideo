"""LangChain chat models per role, and schema-constrained generation with validate-and-retry.

Small local models are reliable when the output is constrained by a JSON Schema (Ollama `format`),
then checked by code, and retried with the *specific* errors when a check fails.
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable, Sequence

import jsonschema
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from .. import prompts
from .config import ai as ai_config

from . import node
from .helpers.messages import human_message, strip_think
from .jobs import check_cancel, log

RETRY_TEMPERATURE = float(ai_config()["retryTemperature"])

Check = Callable[[Any], tuple[Any, list[str]]]


def chat_model(role: str, settings: dict | None = None, temperature: float | None = None) -> BaseChatModel:
    s = settings or node.settings()
    r = {**s["roles"][role], **({"temperature": temperature} if temperature is not None else {})}
    if r["provider"] == "openai":
        return ChatOpenAI(
            model=r["model"],
            base_url=r.get("baseUrl") or "http://127.0.0.1:8080/v1",
            api_key=r.get("apiKey") or "not-needed",
            temperature=r["temperature"],
        )
    # The role's context size is sent as is (Node keeps roles on one model at one size, so Ollama never reloads
    # between them); 0 sends none, and the Ollama app's own "Context length" setting applies.
    return ChatOllama(
        model=r["model"],
        base_url=s["ollamaUrl"],
        temperature=r["temperature"],
        num_ctx=r["numCtx"] or None,
        keep_alive=r["keepAlive"],
        reasoning=bool(r.get("think")),
    )


def model_name(role: str, settings: dict | None = None) -> str:
    return (settings or node.settings())["roles"][role]["model"]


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
    temperature: float | None = None,
) -> Any:
    """One schema-constrained call. `check(value) -> (value, errors)` repairs and validates; errors are
    sent back to the model on retry. `temperature` overrides the role's (e.g. so a model stops repeating
    itself). Returns a dict (or the pydantic model dumped to a dict)."""
    s = node.settings()
    model = chat_model(role, s, temperature)
    runnable = model.with_structured_output(schema, method="json_schema", include_raw=True)
    messages: list[BaseMessage] = [SystemMessage(system)]
    for u, a in examples:
        messages += [HumanMessage(u), AIMessage(json.dumps(a, ensure_ascii=False))]
    messages.append(human_message(prompt, images))

    attempts = int(s["llm"]["maxRetries"]) + 1
    last: list[str] = []
    # A retry at temperature 0 often repeats the rejected answer token for token (seen: three identical 5k-token
    # outputs despite the error feedback), so retries sample a little more freely.
    base = temperature if temperature is not None else float(s["roles"][role].get("temperature", 0))
    retry_runnable = chat_model(role, s, max(base, RETRY_TEMPERATURE)).with_structured_output(schema, method="json_schema", include_raw=True) if base < RETRY_TEMPERATURE else runnable
    for attempt in range(1, attempts + 1):
        check_cancel()
        t0 = time.time()
        out = (runnable if attempt == 1 else retry_runnable).invoke(messages)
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
        messages += [AIMessage(str(raw.content)), HumanMessage(prompts.line("retry", errors="\n- ".join(errors)))]
    raise RuntimeError(f"{task}: model output failed validation after {attempts} attempts: {'; '.join(last)}")
