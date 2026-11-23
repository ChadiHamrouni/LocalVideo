# LocalReel

A local-first AI video studio. Small local models **direct**: they plan the story, write the copy and voice-over, source footage, write animation code and review frames. Hand-built templates, [Manim](https://www.manim.community) and [HyperFrames](https://github.com/heygen-com/hyperframes) **render** to MP4. Nothing leaves your machine.

## How it works: from a sentence to an MP4

```mermaid
flowchart LR
  IN(["Text prompt<br/>or chat message"]) --> AG

  subgraph P["1 · Plan"]
    AG["Assistant agent<br/>multimodal LLM<br/>tool calling · web search"] --> DIR["Film director<br/>multimodal LLM<br/>acts · distinct shots · JSON"]
    DIR --> CUT["Shot splitter<br/>code: 1–3 cuts per shot"]
  end

  subgraph M["2 · Source media"]
    SR["Web search<br/>text · photos · video"] --> EMB["Footage scoring<br/>image–text encoder<br/>every second · motion · car colour"]
    EMB --> CHK["Final frame check<br/>multimodal LLM<br/>unsafe · plates · overlays"]
    CHK --> HI["720p re-download<br/>aligned to the scored frames<br/>trimmed to one continuous shot"]
  end

  subgraph AN["2b · Animate"]
    TPL["Templates<br/>title · counter · equation<br/>chart · graph"]
    COD["Coder model<br/>code LLM, no tools, no web<br/>Manim skill"] --> SBX["Sandboxed worker<br/>static check · auto-repair<br/>render · frame checks"]
  end

  subgraph A["3 · Sound"]
    TTS["Narrator<br/>neural text-to-speech"] --> ASR["Listen-back<br/>speech recognition"]
    MUS["Soundtrack<br/>music generation model"] --> BT["Beat grid + energy<br/>beat tracking"]
    SFX["Sound design<br/>synthesized"]
  end

  subgraph R["4 · Assemble and render"]
    ED["Edit<br/>shots cut on beats · drive act on the lift<br/>templates · camera moves"] --> CR["Frames<br/>HTML/CSS in headless Chromium"]
    CR --> MX["Mix and encode<br/>transitions · 3-bus audio · loudness"]
  end

  CUT --> SR
  CUT --> TTS
  CUT --> MUS
  AG --> TPL
  AG -- "your words only" --> COD
  HI --> ED
  TPL --> ED
  SBX --> ED
  ASR --> ED
  BT --> ED
  SFX --> MX
  MX --> OUT(["MP4"])
```

Film mode runs as a LangGraph graph: plan, then music, footage and narration in parallel, then assembly. Each branch holds its own resource limit (threads, downloads, GPU requests).

### The models, by architecture and job

| Model type | Architecture | What it does in LocalReel | Runs on |
|---|---|---|---|
| **Multimodal LLM** (~4–9B) | Decoder-only transformer with an image encoder | Chat agent (picks and calls tools), brief extraction, storyboard and shot list, template choice, on-screen copy and narration, image captions, final check of chosen frames | GPU (Ollama) |
| **Coder LLM** (~9B, a separate setting) | Decoder-only transformer | Writes Manim scene code for custom animations (physics, motion, geometry). It has no tools and never sees web pages | GPU (Ollama) |
| **Image–text embedding model** (CLIP family) | Dual encoder: efficient image encoder + text transformer, trained contrastively; used zero-shot with paired yes/no prompts | Ranks videos and photos; rejects frames with people, an amateur look, on-screen text or unsafe content; scores motion and car colour; matches the best 2-second moment to each shot | CPU |
| **Text-to-speech** | Compact neural TTS (~100M parameters) | The narrator's voice | CPU |
| **Speech recognition** | FastConformer encoder + token-and-duration transducer decoder | Listens back to every narration line (word error rate), and produces word timings that drive voice-synced animation | CPU |
| **Music generation** | Autoregressive transformer over neural audio-codec tokens, conditioned on a text encoder | An original soundtrack per film, prompted by the film's look | CPU |

Not machine learning, but part of the pipeline:
- Beat tracking (onset envelope + dynamic programming) gives the cut grid, and per-beat loudness finds where the music lifts.
- Sound effects are synthesized with ffmpeg; a procedural composer is the music fallback.
- Footage is aligned and trimmed using tiny grayscale frames (frame matching, cut detection).
- Rendering is deterministic: HTML/CSS → frames → ffmpeg, and Manim (Cairo) for animations.

Four processes:
- **Node** (`src/backend`): storage, block schemas, voice timing, preview, rendering, mixing.
- **Python AI service** (`sidecar/ai`): LangChain + LangGraph + Ollama for every language-model call, the agents, footage scoring and music generation.
- **Python speech service** (`sidecar/app.py`): speech recognition and TTS.
- **Manim worker** (`sidecar/animator`): its own environment, one process per render.

The AI service never writes project files: it commits changes through the Node API, so validation and voice timing are always applied.

## Why it works with 4–9B models

| Small-model weakness | What compensates |
|---|---|
| Shaky at writing animation code | Most visuals are hand-tuned **blocks** with typed props, and common animations are **Manim templates** filled with data. Custom scenes go to a coder model with a **compressed Manim skill**: two complete working examples, a list of old API names to avoid, and layout and timing rules. Its API names were checked against the installed Manim (0.22) |
| Invents Manim parameters and names | The worker **repairs them mechanically** without asking the model again: drops invented keywords, maps misnamed constants, adds a missing `.animate`. Real errors go back to the model with the failing line and a likely cause |
| Breaks JSON / hallucinates fields | **Constrained decoding** from each block's Zod schema (exported as JSON Schema to LangChain `with_structured_output`) |
| Pads long lists by copying them | The film director writes **~6–12 distinct shots in four acts**; code dedupes them, orders the acts and splits shots into cuts |
| Invents numbers or facts | Optional (Settings: strict facts): code rejects any number that isn't in the brief or a cited web source |
| Loses its place in multi-step edits | Agent tools are typed, serialized, and resolve scene numbers against a snapshot per model turn |
| Loses track in long prompts | **Hierarchical** calls: outline, then template, then fill, each short with one task |
| Small mistakes | **Deterministic repair** first (cheap), then **retry with the exact validator errors** |
| Bad at timing math | Code derives durations from the generated audio, the music's beats and the block's reading time |
| Weak open-ended critique | **Yes/no** vision questions, image–text probes and exact structural checks (blank frames, cut-off content, objects never added) |
| Mispronunciations go unnoticed | **Listen-back**: STT re-transcribes each line and scores it by word error rate |
| Model swapping kills speed on 8 GB | One multimodal model serves chat, planning and vision so it stays loaded; only animation code uses the bigger coder |

## Security: model-written code

The chat agent reads web pages, so anything it writes could carry instructions planted in a page. Model-written code is therefore handled with **privilege separation**:
- **The coder model has no tools and never browses.** It receives the user's own words, plus the agent's description only when no web page was read that turn.
- **The worker is the hard boundary.** Before any code runs, a static check (`sidecar/animator/codecheck.py`):
  - allows only `manim`, `numpy`, `math` and `random` imports;
  - blocks file and system access, `eval`/`exec`, and dunder or private attribute access;
  - blocks Manim classes that read files and any change to Manim's config;
  - blocks LaTeX file and shell commands.
- **At runtime** the code gets a stripped-down set of builtins and an import guard, in a separate process with a time limit.

Downloaded footage is imported silent: online clips carry other people's soundtracks, so films make all their own sound.

## Setup

Requirements: Node 22+, Python 3.10–3.13 with [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com), and Chrome (optional; HyperFrames downloads one otherwise). FFmpeg is bundled via npm. For LaTeX equations in animations, a LaTeX install such as [MiKTeX](https://miktex.org) or TeX Live.

```powershell
npm install
cd sidecar; uv sync; uv run python download_models.py; cd ..   # Kokoro (~350 MB) + Parakeet int8 (~670 MB)
cd sidecar/animator; uv sync; cd ../..                         # Manim worker (~300 MB, separate environment)
ollama pull qwen3.5:9b      # default for every role and the animation coder
ollama pull qwen3.5:4b      # faster on an 8 GB GPU: set planner, router and vision to it in Settings
```

## Run

```powershell
npm run dev        # backend :8790 + speech :8765 + AI service :8766 + UI :5173 + Electron window
npm run dev:web    # same, without Electron: open http://localhost:5173
npm run dev:ai     # only the AI service (restart it after editing sidecar/ai)
npm run smoke      # end-to-end test against running services
```

## Changing models

Open **Models & settings** in the app, or edit `data/settings.json`.
- **Roles:** each role (`planner`, `router`, `vision`) has its own provider: any Ollama model, or any OpenAI-compatible endpoint (llama.cpp server, vLLM, LM Studio, a cloud API). The model list shows each installed model's capabilities and greys out models that lack what a role needs (vision needs image input). **Test** sends a small structured request and shows the latency.
- **Animation coder:** `assistant.animatorModel` picks the model that writes Manim code. A 9B rendered all three test scenes where a 4B managed one.
- **Speech:** the STT model (Parakeet v3/v2, Canary, Whisper), TTS voice, language and speed are set on the same page. New speech providers go in `sidecar/app.py` (`STT_PROVIDERS` / `TTS_PROVIDERS`).

## Layout

```
src/backend/
  settings.ts           role-based model config (zod), persisted in data/settings.json
  ai.ts                 client for the Python AI service (streamed jobs, progress relay, cancel)
  ollama.ts             installed-model discovery for the Models page
  catalog/blocks.ts     scene templates: schema + HTML/CSS renderer + few-shot example
  catalog/shots.ts      film templates: cinematic shot (camera moves), kinetic type, end card, collage, Manim clip
  pipeline/scenes.ts    block checks, durations, narration (cached by text + voice) + listen-back
  pipeline/critic.ts    hyperframes check + frame capture (vision questions run in Python)
  render/compose.ts     project -> HyperFrames HTML (film and per-scene documents), looks, transitions
  render/renderer.ts    content-addressed shot cache, background pre-render, parallel renders, 3-bus mix
  render/sfx.ts         synthesized sound design placed from the edit (footage clips are silent)
  server.ts             REST + SSE API, job runner with cancellation
src/ui/                 React UI (NLE editor: inspector, program monitor, media bin, timeline)
sidecar/app.py          FastAPI speech service: speech recognition, TTS, procedural music fallback
sidecar/ai/             FastAPI AI service (LangChain / LangGraph)
  server.py             entry point; long jobs stream NDJSON progress
  core/                 models per role + structured output with validate-and-retry, jobs, backend client
  agents/               chat agent (tool calling), film graph (plan → music ‖ footage ‖ narration → assemble),
                        director, animation coder (no tools; render-and-repair loop)
  tools/                the agent's tools by area: scenes, style, media, research, production, animation
  media/                footage scoring, alignment and trimming; vision checks; video/photo/web sourcing;
                        MusicGen; Manim runner and frame checks
  prompts/              every prompt as an editable .md file (incl. the Manim skill); looks.json (style + music per look)
  context/              what models are told: facts, the video's state, colors
  memory/               notes/*.md you can edit (brand, style, rules), injected into the prompts; chat history
  evals/                `uv run python -m ai.evals.run` (agent tool routing)
sidecar/animator/       Manim worker, own environment: templates (title, counter, equation, chart, graph),
                        sandboxed model-written scenes (codecheck.py), mechanical auto-repair
sidecar/tests/          unit tests for the deterministic rules and the code sandbox (`uv run pytest`)
tests/smoke.ts          end-to-end smoke test (`npm run smoke`)
electron/main.cjs       desktop shell
```

## Adding a block

Add a `defineBlock({...})` to `src/backend/catalog/blocks.ts` with: a Zod schema (use `.max()` and `.describe()`, since the model sees both), `purposes`, `minDuration`, a `render` that returns HTML plus CSS using `@keyframes` (driven by `--d` delays), and one `example`. Animations must be deterministic: CSS only, finite, with no timers or `Math.random`.

## Adding an animation template

Add a `Scene` subclass to `sidecar/animator/render.py` (read its data from `self.spec`, its colors from the theme, and end with `hold_rest`), register it in `KINDS`, add its fields to the `animate` tool in `sidecar/ai/tools/animation.py`, and extend `validate()` in `sidecar/ai/media/animate.py`.
