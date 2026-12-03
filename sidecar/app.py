"""LocalReel's Python entry point (the only one): two services, each in its own process, and the one-off commands.

    uv run uvicorn app:speech_app --factory --host 127.0.0.1 --port 8765   # speech recognition, TTS, music composer
    uv run uvicorn app:ai_app --factory --host 127.0.0.1 --port 8766       # every model call: agents, film, frame review
    uv run python app.py download-models          # Kokoro TTS files + the default STT model
    uv run python app.py tag-items [--all]        # the model tags library items by kind (needs the backend + Ollama)
    uv run python app.py describe-icons [--all]   # the model describes every icon for search (needs the backend + Ollama)
    uv run python app.py eval [suite ...]         # model evals (tool routing); results in ai/evals/results
    uv run python app.py eval-icons [--model]     # icon matching eval and threshold sweep

The services stay separate processes so heavy speech models and the agents' models never share memory or a crash.
Each is built on demand (`--factory`), so one never imports the other's libraries. Endpoints live in ai/routes,
their request bodies in ai/models.
"""

import os
import sys

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
# The Windows console defaults to a legacy code page; titles, captions and logs are Unicode.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass

from fastapi import FastAPI  # noqa: E402


def speech_app() -> FastAPI:
    from ai.routes import speech

    app = FastAPI(title="LocalReel speech")
    app.include_router(speech.router)
    return app


def ai_app() -> FastAPI:
    from ai import prompts
    from ai.routes import agents, vision

    prompts.looks(), prompts.film()  # hand-edited option files (models/film.py): a typo fails here, not minutes into a film
    app = FastAPI(title="LocalReel AI")
    app.include_router(agents.router)
    app.include_router(vision.router)
    return app


def _command(name: str, args: list[str]) -> None:
    if name == "download-models":
        from ai.media.download_models import download

        download()
    elif name == "tag-items":
        from ai.batch.tag_items import tag_items

        print(f"{tag_items(redo='--all' in args)} items tagged")
    elif name == "describe-icons":
        from ai.batch.describe_icons import describe

        print(f"{describe(redo='--all' in args)} icons described")
    elif name == "eval":
        from ai.evals.run import main

        main(args)
    elif name == "eval-icons":
        from ai.evals.icons import main

        main(args)
    elif name == "musicgen-worker":  # started by ai/media/music_gen.py, one process per track
        from ai.media.music_gen import worker

        worker(args[0])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    _command(sys.argv[1] if len(sys.argv) > 1 else "", sys.argv[2:])
