# Contributing to LocalReel

Thanks for helping. Bug reports, fixes, new templates, film options and docs are all welcome.

## Before you start

- **Bugs:** open an issue with what you asked for, what you got, and the logs (`%APPDATA%\LocalReel\logs` in the installed app, or the terminal running `npm run dev`). A frame or a short clip of the result helps a lot.
- **Bigger changes** (a new tool for the assistant, a new pipeline step, a new dependency): open an issue first so we can agree on the approach before you write it.

## Set up

Requirements: Node 22+, Python 3.10–3.13 with [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com), Google Chrome.

```powershell
npm install
cd sidecar; uv sync; uv run python app.py download-models; cd ..
ollama pull qwen3.5:4b; ollama pull nomic-embed-text

npm run dev:web    # backend :8790, speech :8765, AI :8766, UI http://localhost:5173
```

The [README](README.md#develop) explains what each process does.

## How the code is organized

LocalReel splits the work between a small local model and code: the model makes short, single-purpose choices; code validates, edits, times and renders. Keep that split when you add something.

- **TypeScript (`src/`) is structure and rendering only:** field types and limits, render code, storage. No wording for models there: no descriptions, examples, purposes or lists of creative choices.
- **What models are told lives in Python data:** prompts are `.md` files in `sidecar/ai/prompts`; template meanings are in `templates.json`; film narrators, structures and per-look pacing are in `film.json` and `looks.json`. To add a narrator, a film structure or a look, describe it there; the model picks from it and no code change is needed.
- **Python layout (`sidecar/ai`):** endpoints in `routes/`, every Pydantic model in `models/`, logic in `agents/`, `tools/`, `context/`, `media/`, `core/`. Small utilities go in that folder's `helpers/` package.
- **Model names and tuning** (temperatures, context sizes, threads) belong in `localreel.config.json`, never in code.
- **Use LangChain and LangGraph** where they already cover something (agent middleware, message trimming, embeddings, graph state) instead of writing your own.
- **Fix weak model output at the source:** if a result needs special-case code, give the model better context or tools, or a narrower choice. Avoid one-off patches that help only one video.
- **Assistant tool modules** (`sidecar/ai/tools/*.py`) must not use `from __future__ import annotations`: tool schemas need their types at runtime.

## Check your change

```powershell
cd sidecar; uv run pytest; uvx ruff check ai tests --select F,E9; cd ..
npm run typecheck
```

Depending on what you touched:

- **Templates or colors:** `npm run test:text-fit` and `npm run test:contrast`.
- **The assistant's tools or prompts:** the routing eval, with the backend running: `cd sidecar; uv run python app.py eval`.
- **Anything end to end:** `npm run smoke` against running services.

For changes to what a video looks or sounds like, make one video before and after, and add a frame or a clip to the pull request.

## Pull requests

- Keep each pull request to one change, and say what it changes and how you checked it.
- New behavior comes with a test in `sidecar/tests` when it can be tested without a model.
- Don't commit generated files, caches, model weights, `settings.json` or anything with API keys.

## License

By contributing, you agree that your contributions are licensed under the [MIT License](LICENSE).
