import Fastify from "fastify";
import cors from "@fastify/cors";
import fastifyStatic from "@fastify/static";
import fs from "node:fs";
import path from "node:path";
import { z } from "zod";
import { CACHE_DIR, DATA_DIR, HF_RUNTIME_FILE, UI_DIR, projectDir } from "./paths.js";
import { loadSettings, saveSettings, ROLE_IDS, ROLE_INFO } from "./settings.js";
import { listOllamaModels } from "./ollama.js";
import { ai, BriefOut } from "./ai.js";
import { createProject, deleteProject, listProjects, mustGetProject, newId, saveProject, withProject } from "./store.js";
import { ASPECT_SIZE, Aspect, Asset, Brief, Scene, Theme, TRANSITION_IDS, TRANSITIONS } from "./model.js";
import { LOOKS } from "./render/compose.js";
import { CAMERAS, COLLAGE_LAYOUTS, FRAMES, TEXT_STYLES, TYPE_STYLES } from "./catalog/shots.js";
import { autoTransition, blockCatalog, catalogInfo, checkBlockProps, sceneDuration, synthLine, voiceProject, voiceScene } from "./pipeline/scenes.js";
import { describeAsset, describePending, reviewProject } from "./pipeline/critic.js";
import { ensureMusic, onBeat, prerenderScenes, renderFilm, sceneDir, transitionSec, writePreview } from "./render/renderer.js";
import { liveness, livenessIssues } from "./render/liveness.js";
import { FFMPEG, FFPROBE, run } from "./render/hyperframes.js";
import { speech } from "./speech.js";
import { bus, log, recentEvents, type AppEvent } from "./events.js";
import { getBlock } from "./catalog/blocks.js";
import { itemSummary, modelVars, registry, usableItems } from "./catalog/registry.js";
import { candidates, itemLooks } from "./catalog/candidates.js";
import { sceneStills } from "./render/stills.js";
import { itemTags, saveItemTags, slots } from "./catalog/tags.js";

const PORT = Number(process.env.LOCALREEL_PORT ?? 8790);
const app = Fastify({ bodyLimit: 60 * 1024 * 1024 });
// Accept body-less POSTs from any client (curl, PowerShell) regardless of content-type.
app.addContentTypeParser("application/x-www-form-urlencoded", { parseAs: "string" }, (_req, body, done) => done(null, body ? Object.fromEntries(new URLSearchParams(String(body))) : {}));
await app.register(cors, { origin: true });
await app.register(fastifyStatic, { root: DATA_DIR, prefix: "/files/", decorateReply: false, cacheControl: false });
if (UI_DIR && fs.existsSync(path.join(UI_DIR, "index.html"))) {
  // Packaged app: the built UI from the backend itself, so the Electron window needs no dev server.
  await app.register(fastifyStatic, { root: UI_DIR, prefix: "/", decorateReply: false, index: ["index.html"] });
}

// ---------- jobs: one long task per project at a time, cancellable ----------
const jobs = new Map<string, { name: string; startedAt: number; ctrl: AbortController }>();
function startJob(projectId: string, name: string, fn: (signal: AbortSignal) => Promise<unknown>) {
  if (jobs.has(projectId)) throw Object.assign(new Error(`Busy: ${jobs.get(projectId)!.name} is running`), { statusCode: 409 });
  const ctrl = new AbortController();
  jobs.set(projectId, { name, startedAt: Date.now(), ctrl });
  bus.emit("event", { ts: Date.now(), kind: "progress", topic: name, message: "started", projectId, progress: 0 } satisfies AppEvent);
  fn(ctrl.signal)
    .catch((e) => {
      log(name, ctrl.signal.aborted ? "cancelled" : (e as Error).message, ctrl.signal.aborted ? "warn" : "error", projectId);
      return withProject(projectId, (p) => {
        if (p.status !== "ready") p.status = p.scenes.length ? "ready" : "draft";
        return saveProject(p);
      }).catch(() => {});
    })
    .finally(() => {
      jobs.delete(projectId);
      bus.emit("event", { ts: Date.now(), kind: "progress", topic: name, message: "finished", projectId, progress: 1 } satisfies AppEvent);
    });
  return { started: name };
}

app.setErrorHandler((err: any, _req, reply) => {
  const status = err.statusCode ?? (err instanceof z.ZodError ? 400 : 500);
  reply.status(status).send({ error: err instanceof z.ZodError ? z.prettifyError(err) : err.message });
});

// ---------- system ----------
app.get("/hf-runtime.js", (_req, reply) => reply.type("application/javascript").send(fs.createReadStream(HF_RUNTIME_FILE)));

app.get("/api/health", async () => {
  const s = loadSettings();
  const [ollama, sidecar, aiService] = await Promise.all([
    fetch(`${s.ollamaUrl}/api/version`).then((r) => r.json()).then((j: any) => ({ ok: true, version: j.version })).catch((e) => ({ ok: false, error: String(e.message) })),
    speech.health().catch((e) => ({ ok: false, error: String(e.message) })),
    ai.health().catch((e) => ({ ok: false, error: String(e.message) })),
  ]);
  const roleModels = [...new Set(ROLE_IDS.filter((id) => s.roles[id].provider === "ollama").map((id) => s.roles[id].model))];
  const installed: string[] | null = ollama.ok
    ? await fetch(`${s.ollamaUrl}/api/tags`).then((r) => r.json()).then((j: any) => (j.models ?? []).map((m: any) => String(m.name))).catch(() => null)
    : null;
  const has = (m: string) => !installed || installed.some((n) => n === m || n === `${m}:latest`);
  const missing = [...new Set([...roleModels, ...((aiService as any).models ?? [])])].filter((m) => !has(m));
  return {
    ok: true,
    ollama: { ...ollama, url: s.ollamaUrl, roleModels, missing },
    sidecar,
    ai: aiService,
    logs: process.env.LOCALREEL_LOGS ?? null,
    jobs: [...jobs].map(([id, j]) => ({ projectId: id, name: j.name, startedAt: j.startedAt })),
  };
});

app.get("/api/events", (req, reply) => {
  reply.raw.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache", connection: "keep-alive", "access-control-allow-origin": "*" });
  const send = (e: AppEvent) => reply.raw.write(`data: ${JSON.stringify(e)}\n\n`);
  recentEvents().forEach(send);
  bus.on("event", send);
  const ping = setInterval(() => reply.raw.write(": ping\n\n"), 15000);
  req.raw.on("close", () => {
    clearInterval(ping);
    bus.off("event", send);
  });
});

// ---------- settings + models ----------
app.get("/api/settings", async () => ({ settings: loadSettings(), roles: ROLE_IDS.map((id) => ({ id, ...ROLE_INFO[id] })) }));
app.put("/api/settings", async (req) => ({ settings: saveSettings(req.body) }));

app.get("/api/models", async () => {
  const s = loadSettings();
  const ollama = await listOllamaModels(s.ollamaUrl).catch(() => []);
  const speechProviders = await speech.providers().catch(() => null);
  return { ollama, speech: speechProviders };
});

app.get("/api/catalog", async () => catalogInfo());

// ---------- projects ----------
app.get("/api/projects", async () => listProjects());
app.post("/api/projects", async (req) => {
  const body = z
    .object({
      name: z.string().optional(),
      /** Simple path: one description + length; the planner model extracts the brief. */
      prompt: z.string().min(3).max(4000).optional(),
      durationSec: z.number().int().min(10).max(180).optional(),
      brief: Brief.optional(),
      theme: Theme.partial().optional(),
      aspect: Aspect.optional(),
    })
    .refine((b) => b.prompt || b.brief, "Provide a prompt or a brief")
    .parse(req.body);
  let brief: unknown = body.brief;
  let theme: Record<string, unknown> | undefined = body.theme;
  if (!brief) {
    const { theme: picked, ...out } = BriefOut.parse(await ai.brief(body.prompt!, body.durationSec ?? 30));
    brief = { ...out, durationSec: body.durationSec ?? 30 };
    theme = { ...picked, ...(body.theme ?? {}) };
  }
  const p = createProject({ name: body.name, brief, theme, aspect: body.aspect });
  writePreview(p);
  return p;
});
app.get("/api/projects/:id", async (req: any) => {
  const project = mustGetProject(req.params.id);
  // An export the user deleted from disk shouldn't show up as a broken "Your video" player.
  if (project.lastRender && !fs.existsSync(path.join(projectDir(project.id), project.lastRender.file))) project.lastRender = undefined;
  return { project, job: jobs.get(req.params.id)?.name ?? null };
});
app.patch("/api/projects/:id", async (req: any) => {
  const body = z
    .object({
      name: z.string().optional(),
      brief: Brief.partial().optional(),
      theme: Theme.partial().optional(),
      aspect: Aspect.optional(),
      status: z.enum(["draft", "planning", "ready"]).optional(),
      audioStyle: z.enum(["plain", "film"]).optional(),
      musicTrack: z.object({ file: z.string(), bpm: z.number(), offset: z.number().default(0) }).nullable().optional(),
      narrator: z.object({ voice: z.string(), speed: z.number().min(0.5).max(2) }).nullable().optional(),
      musicVariant: z.number().int().min(0).optional(),
      /** Remove every scene (a full rewrite starts from an empty storyboard). */
      clearScenes: z.boolean().optional(),
    })
    .parse(req.body);
  // zod's .partial() still fills in defaults, so merge only the keys the client actually sent
  // (otherwise patching one feature would reset the length, tone, CTA... to their defaults).
  const sent = (key: "brief" | "theme") => {
    const raw = (req.body as any)?.[key] ?? {};
    return Object.fromEntries(Object.entries((body as any)[key] ?? {}).filter(([k]) => k in raw));
  };
  return withProject(req.params.id, (p) => {
    if (body.brief) body.brief = sent("brief");
    if (body.theme) body.theme = sent("theme");
    if (body.name) p.name = body.name;
    if (body.status) p.status = body.status;
    if (body.audioStyle) p.audioStyle = body.audioStyle;
    if (body.musicTrack !== undefined) p.musicTrack = body.musicTrack ?? undefined;
    if (body.narrator !== undefined) p.narrator = body.narrator ?? undefined;
    if (body.musicVariant !== undefined) p.musicVariant = body.musicVariant;
    if (body.clearScenes) p.scenes = [];
    if (body.brief) p.brief = Brief.parse({ ...p.brief, ...body.brief });
    if (body.theme) p.theme = Theme.parse({ ...p.theme, ...body.theme });
    if (body.aspect) p.aspect = body.aspect;
    writePreview(p);
    return saveProject(p);
  });
});
app.delete("/api/projects/:id", async (req: any) => {
  jobs.get(req.params.id)?.ctrl.abort();
  deleteProject(req.params.id);
  return { ok: true };
});
app.post("/api/projects/:id/cancel", async (req: any) => {
  jobs.get(req.params.id)?.ctrl.abort();
  return { ok: true };
});

// assets (JSON base64 upload keeps the API dependency-free)
app.post("/api/projects/:id/assets", async (req: any) => {
  const body = z.object({ name: z.string(), dataBase64: z.string(), describe: z.boolean().default(true) }).parse(req.body);
  const ext = path.extname(body.name).toLowerCase();
  const kind = [".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"].includes(ext) ? "image" : [".mp4", ".webm", ".mov"].includes(ext) ? "video" : null;
  if (!kind) throw Object.assign(new Error(`Unsupported file type ${ext}`), { statusCode: 400 });
  const id = `asset_${newId(4)}`;
  const file = `assets/${id}${ext}`;
  const p = await withProject(req.params.id, (p) => {
    fs.mkdirSync(path.join(projectDir(p.id), "assets"), { recursive: true });
    fs.writeFileSync(path.join(projectDir(p.id), file), Buffer.from(body.dataBase64.replace(/^data:[^,]+,/, ""), "base64"));
    p.assets.push(Asset.parse({ id, file, kind }));
    return saveProject(p);
  });
  // A running describe job picks up later uploads by itself (describePending loops until none are left).
  if (body.describe && kind === "image" && !jobs.has(p.id)) startJob(p.id, "describe", (sig) => describePending(p.id, sig));
  return p;
});
/**
 * Import a local file by path (desktop app: drag-drop gives real paths; no 60 MB upload limit).
 * Videos are normalized to constant-frame-rate H.264 so HyperFrames can seek them precisely.
 */
app.post("/api/projects/:id/assets/import", async (req: any) => {
  const body = z
    .object({
      path: z.string().min(1),
      describe: z.boolean().default(true),
      /** Provenance (shown as an on-screen credit, kept with the project). */
      credit: z.string().max(300).default(""),
      source: z.string().max(500).default(""),
      license: z.string().max(60).default(""),
      caption: z.string().max(300).default(""),
      /** Import only this part of a video (seconds): one short encode instead of the whole download. */
      ss: z.number().min(0).optional(),
      t: z.number().positive().optional(),
      /** Keep the file's sound (off: the film makes all its own sound). */
      audio: z.boolean().default(true),
    })
    .parse(req.body);
  if (!fs.existsSync(body.path)) throw Object.assign(new Error(`No such file: ${body.path}`), { statusCode: 400 });
  const ext = path.extname(body.path).toLowerCase();
  const isImg = [".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"].includes(ext);
  const isVid = [".mp4", ".webm", ".mov", ".mkv"].includes(ext);
  if (!isImg && !isVid) throw Object.assign(new Error(`Unsupported file type ${ext}`), { statusCode: 400 });
  const id = `asset_${newId(4)}`;
  const file = `assets/${id}${isVid ? ".mp4" : ext}`;
  const dest = path.join(projectDir(req.params.id), file);
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  if (isVid) {
    const fps = loadSettings().render.fps;
    const trim = [...(body.ss !== undefined ? ["-ss", body.ss.toFixed(3)] : []), ...(body.t !== undefined ? ["-t", body.t.toFixed(3)] : [])];
    const sound = body.audio ? ["-c:a", "aac", "-b:a", "160k", "-ar", "48000"] : ["-an"];
    const r = await run(FFMPEG, ["-y", "-v", "error", ...trim, "-i", body.path, "-vf", `fps=${fps},format=yuv420p`, "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-g", String(fps), ...sound, "-movflags", "+faststart", dest]);
    if (r.code !== 0) throw new Error(`video import failed: ${r.stderr.slice(-600)}`);
  } else fs.copyFileSync(body.path, dest);
  const probe = await run(FFPROBE, ["-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", dest]);
  const [width, height] = probe.stdout.trim().split(",").map(Number);
  const aprobe = isVid ? await run(FFPROBE, ["-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", dest]) : null;
  const hasAudio = !!aprobe && aprobe.stdout.trim().length > 0;
  const p = await withProject(req.params.id, (p) => {
    p.assets.push(
      Asset.parse({ id, file, kind: isVid ? "video" : "image", width: width || undefined, height: height || undefined, credit: body.credit, source: body.source, license: body.license, caption: body.caption, category: isVid ? "footage" : "", hasAudio }),
    );
    return saveProject(p);
  });
  if (body.describe && isImg && !jobs.has(p.id)) startJob(p.id, "describe", (sig) => describePending(p.id, sig));
  return { ...p, importedAssetId: id };
});

app.delete("/api/projects/:id/assets/:assetId", async (req: any) =>
  withProject(req.params.id, (p) => {
    const a = p.assets.find((x) => x.id === req.params.assetId);
    if (a) fs.rmSync(path.join(projectDir(p.id), a.file), { force: true });
    p.assets = p.assets.filter((x) => x.id !== req.params.assetId);
    for (const s of p.scenes) {
      if ((s.props as any).asset === req.params.assetId) (s.props as any).asset = "none";
      if ((s.props as any).logo === req.params.assetId) (s.props as any).logo = "";
    }
    writePreview(p);
    return saveProject(p);
  }),
);
app.patch("/api/projects/:id/assets/:assetId", async (req: any) => {
  const body = z.object({ caption: z.string().max(300).optional(), category: z.string().max(40).optional() }).parse(req.body);
  return withProject(req.params.id, (p) => {
    const a = p.assets.find((x) => x.id === req.params.assetId);
    if (!a) throw Object.assign(new Error("asset not found"), { statusCode: 404 });
    if (body.caption !== undefined) a.caption = body.caption;
    if (body.category !== undefined) a.category = body.category;
    return saveProject(p);
  });
});
app.post("/api/projects/:id/assets/:assetId/describe", async (req: any) =>
  startJob(req.params.id, "describe", (sig) => describeAsset(req.params.id, req.params.assetId, sig)),
);

// ---------- AI jobs ----------
app.post("/api/projects/:id/storyboard", async (req: any) => startJob(req.params.id, "storyboard", (sig) => ai.storyboard(req.params.id, sig)));
app.post("/api/projects/:id/voice", async (req: any) => startJob(req.params.id, "voice", (sig) => voiceProject(req.params.id, sig)));
const ReviewBody = z.object({ vision: z.boolean().default(true), scenes: z.array(z.string()).optional() });
app.post("/api/projects/:id/review", async (req: any) => {
  const { vision, scenes } = ReviewBody.parse(req.body ?? {});
  return startJob(req.params.id, "review", (sig) => reviewProject(req.params.id, { vision, scenes, signal: sig }));
});
app.post("/api/projects/:id/render", async (req: any) => {
  const { quality } = z.object({ quality: z.enum(["draft", "standard", "looks", "high"]).optional() }).parse(req.body ?? {});
  return startJob(req.params.id, "render", async (sig) => {
    await withProject(req.params.id, (p) => {
      p.status = "rendering";
      return saveProject(p);
    });
    const p = mustGetProject(req.params.id);
    const r = await renderFilm(p, { quality, signal: sig });
    // What the viewer gets over time: frozen pictures and dead air, measured on the exported file.
    const found = liveness(onBeat(p), path.join(projectDir(p.id), r.file), transitionSec());
    for (const f of found) log("render", `${f.kind} in scene ${p.scenes.findIndex((s) => s.id === f.sceneId) + 1}: ${f.from.toFixed(1)}-${f.to.toFixed(1)}s`, "warn", p.id);
    await withProject(req.params.id, (p) => {
      p.status = "ready";
      p.lastRender = { file: r.file, at: Date.now(), seconds: r.seconds };
      return saveProject(livenessIssues(p, found));
    });
  });
});

// ---------- chat: one assistant for the whole video, history saved with the project ----------
app.post("/api/projects/:id/chat", async (req: any) => {
  const { message } = z.object({ message: z.string().min(1).max(2000) }).parse(req.body);
  if (jobs.has(req.params.id)) throw Object.assign(new Error(`Busy: ${jobs.get(req.params.id)!.name} is running. Try again when it finishes.`), { statusCode: 409 });
  await withProject(req.params.id, (p) => {
    p.chat.push({ role: "user", content: message, ts: Date.now(), actions: [] });
    return saveProject(p);
  });
  return startJob(req.params.id, "chat", async (sig) => {
    try {
      const r = await ai.chat(req.params.id, sig);
      await withProject(req.params.id, (p) => {
        p.chat.push({ role: "assistant", content: r.reply, ts: Date.now(), actions: r.actions });
        return saveProject(p);
      });
    } catch (e) {
      // Always answer, even when the model or an action fails, so the conversation never hangs.
      await withProject(req.params.id, (p) => {
        const content = sig.aborted ? "Stopped. Changes finished before you pressed Cancel are kept." : `Sorry, that didn't work: ${(e as Error).message}`;
        p.chat.push({ role: "assistant", content, ts: Date.now(), actions: [] });
        return saveProject(p);
      });
      throw e;
    }
  });
});
app.delete("/api/projects/:id/chat", async (req: any) =>
  withProject(req.params.id, (p) => {
    p.chat = [];
    return saveProject(p);
  }),
);

// ---------- scenes ----------
app.post("/api/projects/:id/scenes/:sceneId/edit", async (req: any) => {
  const { instruction } = z.object({ instruction: z.string().min(2).max(500) }).parse(req.body);
  return startJob(req.params.id, "edit", (sig) => ai.editScene(req.params.id, req.params.sceneId, instruction, sig));
});
app.post("/api/projects/:id/scenes/:sceneId/regenerate", async (req: any) => {
  const { block } = z.object({ block: z.string().optional() }).parse(req.body ?? {});
  if (block) getBlock(block);
  return startJob(req.params.id, "regenerate", (sig) => ai.regenerateScene(req.params.id, req.params.sceneId, block, sig));
});
app.post("/api/projects/:id/scenes/:sceneId/autofix", async (req: any) =>
  startJob(req.params.id, "autofix", (sig) => ai.autofixScene(req.params.id, req.params.sceneId, sig)),
);

/** Manual edits from the UI: validated against the block schema, re-voiced if the narration changed. */
app.patch("/api/projects/:id/scenes/:sceneId", async (req: any) => {
  const body = z
    .object({
      block: z.string().optional(),
      props: z.record(z.string(), z.any()).optional(),
      narration: z.string().optional(),
      message: z.string().optional(),
      locked: z.boolean().optional(),
      hold: z.number().min(0).max(20).optional(),
      transition: z.enum(TRANSITION_IDS).optional(),
      issues: z.array(z.object({ source: z.enum(["validator", "check", "frames", "vision", "audio"]), severity: z.enum(["info", "warning", "error"]), message: z.string() })).optional(),
    })
    .parse(req.body);
  return withProject(req.params.id, async (p) => {
    const i = p.scenes.findIndex((s) => s.id === req.params.sceneId);
    if (i < 0) throw Object.assign(new Error("scene not found"), { statusCode: 404 });
    const s = { ...p.scenes[i] };
    if (body.transition) s.transition = body.transition;
    if (body.block && body.block !== s.block) {
      if (!body.props) throw Object.assign(new Error("changing block manually requires props (or use /regenerate)"), { statusCode: 400 });
      s.block = getBlock(body.block).id;
    }
    if (body.props) {
      const block = getBlock(s.block);
      const parsed = block.schema.parse(body.props);
      s.props = (block.repair ? block.repair(parsed) : parsed) as Record<string, unknown>;
    }
    if (body.message !== undefined) s.message = body.message;
    if (body.locked !== undefined) s.locked = body.locked;
    if (body.hold !== undefined) s.hold = body.hold;
    if (body.narration !== undefined && body.narration !== s.narration) {
      s.narration = body.narration;
      p.scenes[i] = await voiceScene(p, Scene.parse(s)).catch((e) => {
        log("voice", `re-voice failed: ${e.message}`, "warn", p.id);
        return Scene.parse({ ...s, audio: undefined });
      });
    } else p.scenes[i] = Scene.parse(s);
    p.scenes[i].issues = body.issues ?? p.scenes[i].issues.filter((x) => x.source === "audio");
    p.scenes[i].duration = sceneDuration(p.scenes[i]);
    writePreview(p);
    return saveProject(p);
  });
});
/** Insert a scene. With props it is used as-is; without, the planner fills it from purpose + message. */
app.post("/api/projects/:id/scenes", async (req: any) => {
  const body = z
    .object({
      after: z.string().optional(),
      /** 0-based insert position (alternative to `after`). */
      at: z.number().int().min(0).optional(),
      purpose: z.string().min(1).max(40),
      message: z.string().min(3),
      visual: z.string().max(200).default(""),
      block: z.string(),
      props: z.record(z.string(), z.any()),
      narration: z.string().default(""),
      transition: z.enum(TRANSITION_IDS).optional(),
      /** false while a storyboard is being written: voicing runs once at the end. */
      voice: z.boolean().default(true),
      hold: z.number().min(0).max(20).default(0),
      voSpill: z.boolean().default(false),
    })
    .parse(req.body);
  const block = getBlock(body.block);
  return withProject(req.params.id, async (p) => {
    const at = body.at !== undefined ? Math.min(body.at, p.scenes.length) : body.after ? p.scenes.findIndex((s) => s.id === body.after) + 1 : p.scenes.length;
    const parsed = block.schema.parse(body.props);
    const props = (block.repair ? block.repair(parsed) : parsed) as Record<string, unknown>;
    let scene = Scene.parse({ id: newId(6), transition: body.transition ?? autoTransition(), purpose: body.purpose, message: body.message, visual: body.visual, block: block.id, props, narration: body.narration, hold: body.hold, voSpill: body.voSpill });
    if (body.voice) scene = await voiceScene(p, scene).catch(() => scene);
    scene.duration = sceneDuration(scene);
    p.scenes.splice(at, 0, scene);
    writePreview(p);
    return saveProject(p);
  });
});

app.delete("/api/projects/:id/scenes/:sceneId", async (req: any) =>
  withProject(req.params.id, (p) => {
    p.scenes = p.scenes.filter((s) => s.id !== req.params.sceneId);
    writePreview(p);
    return saveProject(p);
  }),
);
app.post("/api/projects/:id/scenes/reorder", async (req: any) => {
  const { order } = z.object({ order: z.array(z.string()) }).parse(req.body);
  return withProject(req.params.id, (p) => {
    const byId = new Map(p.scenes.map((s) => [s.id, s]));
    p.scenes = [...order.map((id) => byId.get(id)).filter((s): s is NonNullable<typeof s> => !!s), ...p.scenes.filter((s) => !order.includes(s.id))];
    writePreview(p);
    return saveProject(p);
  });
});

// ---------- internal API for the Python AI service (no job lock: it runs inside a job) ----------
// The structural vocabularies the AI plans with, from the tables the renderer uses (the AI service keeps no copy):
// transition lengths (null = the Settings dissolve length), each look's tempo, and the shot renderer's options.
app.get("/api/internal/vocab", async () => ({
  transitions: Object.fromEntries(Object.entries(TRANSITIONS).map(([id, t]) => [id, t.sec])),
  looks: Object.fromEntries(Object.entries(LOOKS).map(([id, l]) => [id, { bpm: l.bpm }])),
  cameras: CAMERAS, textStyles: TEXT_STYLES, typeStyles: TYPE_STYLES, frames: FRAMES, collageLayouts: COLLAGE_LAYOUTS,
}));
app.get("/api/internal/blocks", async () => blockCatalog());
app.get("/api/internal/registry/content-items", async () =>
  usableItems().filter((it) => it.vars.some((v) => v.role === "content")).map((it) => ({
    name: it.name, title: it.title, description: it.description, tags: it.tags, slots: slots(it),
    variables: modelVars(it).filter((v) => v.role === "content").map((v) => ({ id: v.id, type: v.type, label: v.label ?? "" })),
  })));
app.get("/api/internal/registry/tags", async () => itemTags());
app.put("/api/internal/registry/tags", async (req: any) => ({ saved: saveItemTags(z.record(z.string(), z.record(z.string(), z.unknown())).parse(req.body)) }));
/** Visuals a project could use, by structure only (catalog/candidates.ts); the AI service ranks them by meaning. */
app.get("/api/internal/visuals/candidates", async (req: any) => {
  const q = z.object({ project: z.string(), closing: z.enum(["0", "1"]).default("0"), content: z.enum(["0", "1"]).default("1"), numbers: z.enum(["0", "1"]).default("0") }).parse(req.query);
  const proj = mustGetProject(q.project);
  const frame = ASPECT_SIZE[proj.aspect];
  return candidates({
    frame: { w: frame.width, h: frame.height }, light: proj.theme.mode === "light", closing: q.closing === "1", content: q.content === "1",
    have: { images: proj.assets.filter((a) => a.kind === "image" || a.kind === "video").length, numbers: q.numbers === "1" },
  });
});
/** Library items' look vectors (CLIP of a rendered still), for the AI service's ranking. */
app.get("/api/internal/registry/looks", async () => itemLooks());
/** A small JSON store the AI service keeps its caches in (it writes no files itself). */
app.get("/api/internal/ai-cache/:name", async (req: any) => {
  const f = path.join(CACHE_DIR, `ai-${z.string().regex(/^[a-z0-9-]+$/).parse(req.params.name)}.json`);
  return fs.existsSync(f) ? JSON.parse(fs.readFileSync(f, "utf8")) : {};
});
app.put("/api/internal/ai-cache/:name", async (req: any) => {
  const f = path.join(CACHE_DIR, `ai-${z.string().regex(/^[a-z0-9-]+$/).parse(req.params.name)}.json`);
  fs.mkdirSync(CACHE_DIR, { recursive: true });
  fs.writeFileSync(f, JSON.stringify(req.body ?? {}));
  return { ok: true };
});
/** Stills of scenes through the real runtime, without rendering video: what the agent looks at (render/stills.ts). */
app.post("/api/internal/projects/:id/stills", async (req: any) => {
  const b = z.object({ scenes: z.array(z.string()).default([]), fracs: z.array(z.number().min(0).max(1)).min(1).max(4).default([0.65]) }).parse(req.body ?? {});
  return { stills: await sceneStills(mustGetProject(req.params.id), b.scenes, b.fracs) };
});
app.get("/api/internal/registry/item/:name", async (req: any) => {
  const it = registry().get(req.params.name);
  if (!it) throw Object.assign(new Error(`No animation named ${req.params.name}`), { statusCode: 404 });
  return { ...itemSummary(it), blocked: it.blocked };
});
app.get("/api/internal/paths", async () => ({ data: DATA_DIR, projects: path.join(DATA_DIR, "projects") }));
app.post("/api/internal/blocks/:block/check", async (req: any) => {
  const { projectId, props } = z.object({ projectId: z.string(), props: z.any() }).parse(req.body);
  return checkBlockProps(mustGetProject(projectId), getBlock(req.params.block).id, props);
});
app.post("/api/internal/projects/:id/voice", async (req: any) => voiceProject(req.params.id));
/** Record narration lines ahead of assembly (the film graph's narration branch). Cached by text + voice. */
app.post("/api/internal/projects/:id/tts", async (req: any) => {
  const { texts } = z.object({ texts: z.array(z.string().min(1)).max(30) }).parse(req.body);
  const p = mustGetProject(req.params.id);
  const out = [];
  for (const text of texts) {
    try {
      const a = await synthLine(p, text);
      out.push({ text, duration: a.duration, wer: a.wer });
    } catch (e) {
      out.push({ text, error: (e as Error).message });
    }
  }
  return out;
});
/** Start rendering every shot into the cache in the background; a later export reuses (or waits for) them. */
app.post("/api/internal/projects/:id/prerender", async (req: any) => {
  const p = mustGetProject(req.params.id);
  // Off (render.prerender): scenes render only when the user exports (saves CPU and RAM while editing).
  if (!loadSettings().render.prerender) return { scenes: 0 };
  prerenderScenes(p).catch((e) => log("render", `pre-render stopped: ${(e as Error).message}`, "warn", p.id));
  return { scenes: p.scenes.length };
});
app.post("/api/internal/projects/:id/music", async (req: any) => {
  const p = mustGetProject(req.params.id);
  const file = await ensureMusic(p);
  writePreview(p);
  return { file };
});
app.post("/api/internal/projects/:id/review", async (req: any) => {
  const { vision, scenes } = ReviewBody.parse(req.body ?? {});
  return reviewProject(req.params.id, { vision, scenes });
});
/** What a scene's page lays out at a few moments (Chrome, animations frozen): measured problems + a table of elements. */
app.post("/api/internal/projects/:id/render", async (req: any) => {
  const r = await renderFilm(mustGetProject(req.params.id));
  await withProject(req.params.id, (x) => {
    x.lastRender = { file: r.file, at: Date.now(), seconds: r.seconds };
    return saveProject(x);
  });
  return { file: r.file, seconds: r.seconds };
});
app.get("/api/internal/voices", async () => {
  const prov: any = await speech.providers().catch(() => null);
  const tts = loadSettings().speech.tts;
  return { provider: tts.provider, voices: prov?.tts?.find((x: any) => x.id === tts.provider)?.voices ?? [] };
});

// Jobs live in memory, so after a restart no project can still be "planning" or "rendering".
for (const p of listProjects()) {
  if (["planning", "voicing", "rendering"].includes(p.status)) {
    p.status = p.scenes.length ? "ready" : "draft";
    saveProject(p);
  }
}

await app.listen({ port: PORT, host: "127.0.0.1" });
log("server", `LocalReel backend on http://127.0.0.1:${PORT} (data: ${DATA_DIR})`);
