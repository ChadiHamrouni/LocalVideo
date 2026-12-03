# LocalReel

A local-first AI video studio for launch videos, demos and short promos. A small local model (Qwen3.5 4B by default) plans and directs; deterministic code edits, mixes and renders. Everything runs on your machine, for free.

## Install (Windows)

Download `LocalReel Setup <version>.exe` from [Releases](https://github.com/ChadiHamrouni/LocalVideo/releases) and run it. You also need:
- [Ollama](https://ollama.com) with `ollama pull qwen3.5:4b` and `ollama pull nomic-embed-text`
- Google Chrome (rendering)

On first launch the app installs its Python environment into `%APPDATA%\LocalReel` (about 3 GB, internet once). Projects, settings and logs live there too.

## How it works

```mermaid
flowchart LR
  IN(["Prompt or chat message"]) --> AG["Assistant<br/>4B LLM, tool calling"]
  AG --> PLAN["Plan<br/>brief · outline · template per scene<br/>schema-constrained JSON"]
  PLAN --> MEDIA["Your media<br/>CLIP matches photos/clips to shots"]
  PLAN --> VOICE["Narration<br/>TTS, checked by speech recognition"]
  PLAN --> MUSIC["Music<br/>written in code, cut on the beat"]
  MEDIA --> ED["Edit + render<br/>HTML templates → HyperFrames → ffmpeg"]
  VOICE --> ED
  MUSIC --> ED
  ED --> REV["Review<br/>DOM check · OCR · CLIP · pixels<br/>vision model only on flagged frames"]
  REV --> OUT(["MP4"])
```

The model never writes animation code or does timing math. It makes short, single-purpose choices (which kind of visual, which template, what words) that are validated in code and retried with the exact errors.

| Small-model weakness | What compensates |
|---|---|
| Can't write good animation code | Picks a hand-built template and fills typed props |
| Breaks JSON | Constrained decoding from each template's schema; deterministic repair, then retry with validator errors |
| Picks badly among ~150 options | Two small choices: a kind (~11), then one of ≤6 that code filtered by structure |
| Loses track in long prompts | Hierarchical calls: outline, then template, then fill |
| Edits more than asked | Tools are scoped to the scenes the user named; quoted words must appear word for word |
| Bad at timing | Durations come from the generated voice, the music's beats and reading time |
| Weak at critique | Fast checks (DOM, OCR, CLIP, pixels) on every frame; the vision model only looks at flagged ones |
| Mispronounces | Every narration line is transcribed back and scored by word error rate |

Everything is swappable: each LLM role takes any Ollama model or OpenAI-compatible endpoint; speech engines (Pocket TTS, Kokoro, Parakeet, Canary, Whisper) are picked on the Models page; MusicGen is available as an alternative to the code composer.

## Develop

Requirements: Node 22+, Python 3.10–3.13 with [uv](https://docs.astral.sh/uv/), Ollama. FFmpeg comes from npm.

```powershell
npm install
cd sidecar; uv sync; uv run python app.py download-models; cd ..
ollama pull qwen3.5:4b; ollama pull nomic-embed-text

npm run dev        # backend :8790, speech :8765, AI :8766, UI :5173, Electron window
npm run dev:web    # same without Electron (http://localhost:5173)
npm run dist       # Windows installer -> release/
```

Tests: `cd sidecar; uv run pytest` (no models needed) and `npm run smoke` (end to end, against running services).

| Process | Code | Does |
|---|---|---|
| Node backend | `src/backend` | storage, template schemas + renderers, voice timing, preview, render, mix |
| AI service | `app:ai_app` → `sidecar/ai/routes/agents.py`, `vision.py` | every model call (LangChain/LangGraph + Ollama): agents, film graph, frame review |
| Speech service | `app:speech_app` → `sidecar/ai/routes/speech.py` | speech recognition, TTS, music composer |
| UI | `src/ui` | React editor |

Both Python services start from `sidecar/app.py`. In `sidecar/ai`: endpoints in `routes/`, every Pydantic model (request bodies and the LLM's structured outputs) in `models/`, the logic in `agents/` (storyboard steps; the `film/` package), `tools/`, `context/`, `media/`, `batch/` and `core/`. Prompts, option sets and per-look tuning are data in `prompts/` (`.md`, `lines.json`, `film.json`, `looks.json`, `templates.json`).

## Configure

Every model name and tuning value is in `localreel.config.json` (the installed app reads `resources\localreel.config.json`). Changes made on the **Models** and **Settings** pages are saved on top of it in `settings.json`.

## Extend

- **Templates:** structure and rendering in `src/backend/catalog/blocks.ts` (Zod schema + HTML/CSS, deterministic CSS animation only); what the model is told about each one (description, kind, field meanings, example) in `sidecar/ai/prompts/templates.json`.
- **Prompts and options:** every prompt is a `.md` file in `sidecar/ai/prompts`; the film narrators, structures and per-look pacing the model picks from are described in `film.json` and `looks.json`, validated when the service starts.
- **Film narrators and structures:** described in `sidecar/ai/prompts/film.json`; the model picks one of each per film, so a new one needs no code.
- **Agent tools:** `sidecar/ai/tools` (scenes, style, production, animation); routing evals with `uv run python app.py eval`.

## Credits

Rendering by [HyperFrames](https://github.com/heygen-com/hyperframes). Icons by [Lucide](https://lucide.dev) (ISC; some from Feather, MIT), bundled in `src/backend/catalog/icon-set.json`.
