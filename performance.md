# LocalReel: performance gains from architecture changes

LocalReel is a local-first AI video studio: small local models (a 4B multimodal LLM, an image–text embedding model, TTS, speech recognition, MusicGen) write, source, voice, score and edit launch films that render to MP4 on a laptop (i7-13650HX, 16 GB RAM, 8 GB GPU).

## CV bullet points

- **Cut end-to-end film generation time by 46% (12.8 → 6.9 min)** by re-architecting a sequential pipeline as a LangGraph DAG (plan → music ‖ footage ‖ narration → assemble) with per-resource concurrency limits (threads, downloads, GPU requests).
- **Made per-frame footage screening ~10× faster (~2.5–3 s → ~0.27 s per frame)** by replacing a 4B vision-LLM check with zero-shot yes/no probes on a CLIP-family image–text model, which made it possible to score every second of footage instead of 3 frames per clip.
- **Raised usable footage from 1–7 clips to 73–97 vetted 2-second moments from 8 sources per film**, by combining editor-style search queries, title filters and per-second embedding scores with cut detection.
- **Caught footage that the earlier checks let through:** frame-level scoring rejected 8 of 10 previously accepted clips (vlogs, off-brand cars, unsafe content), plus a keyword backstop for when the vision model misses danger.
- **Brought full 1080p export down to 3.7 min (19 shots), and re-exports after mix changes to 18 s**, with background pre-rendering, shared in-flight renders and a content-addressed shot cache. Earlier 540p draft exports took about 7–9 min.
- **Cut MusicGen soundtrack generation by 24% (379 → 289 s per 30 s track)** by fitting films into a single generation pass, and isolated the model in a worker process so its ~3.3 GB of RAM is released after each track.
- **Took narration intelligibility in the final mix from 0/6 to 5/6 lines recognized by speech recognition**, with a three-bus mix that ducks music, engine audio and sound effects under the voice.
- **Reached 100% tool-routing accuracy (20/20 eval cases) with a 4B local model** driving a 26-tool LangChain agent, using typed tool schemas, deterministic guards and an automated eval suite.
- **Ran every model role on one 8 GB GPU** (one 4B multimodal model for planning, routing and vision), with CPU-side embedding, TTS, speech recognition and music generation, so the GPU never swaps models.

## How these were measured

- Same request ("regenerate the Ferrari video… maximum capability"), same machine, run back to back: sequential pipeline 768 s vs LangGraph pipeline 415 s (plan 28 s; music 386 s, footage 377 s and narration 13 s in parallel; assemble 0.5 s).
- Frame screening: vision-LLM calls logged at 2.0–3.7 s each; CLIP-family probes scored 14 frames in 3.8 s on CPU.
- Footage: pipeline logs per film (8 sources; 73 and 97 usable moments in two runs). The 8/10 figure comes from re-checking the clips accepted by the earlier pipeline.
- Export: renderer logs (19 shots, 11 already pre-rendered when the export started; full mix-only re-export 18 s).
- Music: 30 s track via continuation (379 s) vs single pass (289 s).
- Narration: the final mix transcribed with the speech-recognition model before and after the mix change.
- Tool routing: `python -m ai.evals.run tool_routing`.
- All numbers are single runs on one laptop, so treat them as indicative rather than averaged benchmarks.
