import Fastify from "fastify";
import cors from "@fastify/cors";
import fastifyStatic from "@fastify/static";
import fs from "node:fs";
import path from "node:path";
import { z } from "zod";
import { DATA_DIR, HF_RUNTIME_FILE, projectDir } from "./paths.js";
import { loadSettings, saveSettings, ROLE_IDS, ROLE_INFO, type RoleId } from "./settings.js";
import { listOllamaModels } from "./ollama.js";
import { ai } from "./ai.js";
import { createProject, deleteProject, listProjects, mustGetProject, newId, saveProject, withProject } from "./store.js";
import { Aspect, Asset, Brief, PURPOSES, Scene, Theme, TRANSITION_IDS } from "./model.js";
import { autoTransition, blockCatalog, catalogInfo, checkBlockProps, sceneDuration, synthLine, voiceProject, voiceScene } from "./pipeline/scenes.js";
import { describeAsset, describePending, reviewProject } from "./pipeline/critic.js";
import { ensureMusic, prerenderScenes, renderFilm, writePreview } from "./render/renderer.js";
import { FFMPEG, FFPROBE, imageForVision, run } from "./render/hyperframes.js";
import { speech } from "./speech.js";
import { bus, log, recentEvents, type AppEvent } from "./events.js";
import { getBlock } from "./catalog/blocks.js";

const PORT = Number(process.env.LOCALREEL_PORT ?? 8790);
const app = Fastify({ bodyLimit: 60 * 1024 * 1024 });
// Accept body-less POSTs from any client (curl, PowerShell) regardless of content-type.
app.addContentTypeParser("application/x-www-form-urlencoded", { parseAs: "string" }, (_req, body, done) => done(null, body ? Object.fromEntries(new URLSearchParams(String(body))) : {}));
await app.register(cors, { origin: true });
await app.register(fastifyStatic, { root: DATA_DIR, prefix: "/files/", decorateReply: false, cacheControl: false });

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
  return { ok: true, ollama, sidecar, ai: aiService, jobs: [...jobs].map(([id, j]) => ({ projectId: id, name: j.name, startedAt: j.startedAt })) };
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

app.post("/api/models/test", async (req) => {
  const { role } = z.object({ role: z.enum(ROLE_IDS) }).parse(req.body);
  const out = await ai.testRole(role);
  return { ok: true, ms: out.ms, output: out.output, model: loadSettings().roles[role as RoleId].model };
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
  const brief = body.brief ?? { ...(await ai.brief(body.prompt!, body.durationSec ?? 30)), cta: "", url: "", durationSec: body.durationSec ?? 30 };
  const p = createProject({ name: body.name, brief, theme: body.theme, aspect: body.aspect });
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
      /** Provenance for footage found online (shown as an on-screen credit, kept with the project). */
      credit: z.string().max(300).default(""),
      source: z.string().max(500).default(""),
      license: z.string().max(60).default(""),
      caption: z.string().max(300).default(""),
      /** Import only this part of a video (seconds): one short encode instead of the whole download. */
      ss: z.number().min(0).optional(),
      t: z.number().positive().optional(),
      /** Keep the file's sound. Footage found online comes in silent: films make their own sound. */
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
    for (const s of p.scenes) if ((s.props as any).asset === req.params.assetId) (s.props as any).asset = "none";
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
/**
 * Import an image from the web (used by the assistant's image tools). The file is downloaded,
 * checked to really be an image, downscaled for rendering, and stored with its credit and license.
 * Returns a small JPEG for the vision model so the AI service can caption it.
 */
app.post("/api/internal/projects/:id/assets/from-url", async (req: any) => {
  const body = z.object({ url: z.string().url(), credit: z.string().max(300), source: z.string().max(500), license: z.string().max(60) }).parse(req.body);
  const r = await fetch(body.url, { headers: { "user-agent": "LocalReel/0.1 (+desktop video editor)" }, signal: AbortSignal.timeout(30000), redirect: "follow" });
  if (!r.ok) throw Object.assign(new Error(`download failed: HTTP ${r.status}`), { statusCode: 502 });
  const type = r.headers.get("content-type") ?? "";
  if (!/^image\/(jpeg|png|webp|gif)/.test(type)) throw Object.assign(new Error(`not an image (${type || "unknown type"})`), { statusCode: 400 });
  const buf = Buffer.from(await r.arrayBuffer());
  if (buf.length > 40 * 1024 * 1024) throw Object.assign(new Error("image is larger than 40 MB"), { statusCode: 400 });
  const id = `asset_${newId(4)}`;
  const file = `assets/${id}.jpg`;
  const dir = path.join(projectDir(req.params.id), "assets");
  fs.mkdirSync(dir, { recursive: true });
  const tmp = path.join(dir, `${id}.download`);
  fs.writeFileSync(tmp, buf);
  // At most 2560 px wide: sharp at 1080p (with room for camera moves) without slowing renders.
  const conv = await run(FFMPEG, ["-y", "-v", "error", "-i", tmp, "-vf", "scale='min(2560,iw)':-2", "-q:v", "2", "-frames:v", "1", path.join(projectDir(req.params.id), file)]);
  fs.rmSync(tmp, { force: true });
  if (conv.code !== 0) throw Object.assign(new Error(`could not read the image: ${conv.stderr.slice(-300)}`), { statusCode: 400 });
  // The real size, measured (photo sites often report the original's size but serve a ~1000 px copy).
  const probe = await run(FFPROBE, ["-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", path.join(projectDir(req.params.id), file)]);
  const [width, height] = probe.stdout.trim().split(",").map(Number);
  await withProject(req.params.id, (p) => {
    p.assets.push(Asset.parse({ id, file, kind: "image", width: width || undefined, height: height || undefined, credit: body.credit, source: body.source, license: body.license }));
    return saveProject(p);
  });
  return { assetId: id, width, height, vision: await imageForVision(path.join(projectDir(req.params.id), file)) };
});
app.post("/api/projects/:id/assets/:assetId/describe", async (req: any) =>
  startJob(req.params.id, "describe", (sig) => describeAsset(req.params.id, req.params.assetId, sig)),
);

// ---------- AI jobs ----------
app.post("/api/projects/:id/storyboard", async (req: any) => startJob(req.params.id, "storyboard", (sig) => ai.storyboard(req.params.id, sig)));
app.post("/api/projects/:id/voice", async (req: any) => startJob(req.params.id, "voice", (sig) => voiceProject(req.params.id, sig)));
app.post("/api/projects/:id/review", async (req: any) => {
  const { vision } = z.object({ vision: z.boolean().default(true) }).parse(req.body ?? {});
  return startJob(req.params.id, "review", (sig) => reviewProject(req.params.id, { vision, signal: sig }));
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
    await withProject(req.params.id, (p) => {
      p.status = "ready";
      p.lastRender = { file: r.file, at: Date.now(), seconds: r.seconds };
      return saveProject(p);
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
      issues: z.array(z.object({ source: z.enum(["validator", "check", "vision", "audio"]), severity: z.enum(["info", "warning", "error"]), message: z.string() })).optional(),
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
      purpose: z.enum(PURPOSES),
      message: z.string().min(3),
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
    let scene = Scene.parse({ id: newId(6), transition: body.transition ?? autoTransition(block.id, body.purpose), purpose: body.purpose, message: body.message, block: block.id, props, narration: body.narration, hold: body.hold, voSpill: body.voSpill });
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
app.get("/api/internal/blocks", async () => blockCatalog());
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
  const { vision } = z.object({ vision: z.boolean().default(true) }).parse(req.body ?? {});
  return reviewProject(req.params.id, { vision });
});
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
