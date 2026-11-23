import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { CACHE_DIR, projectDir } from "../paths.js";
import type { Project } from "../model.js";
import { loadSettings } from "../settings.js";
import { spawnSync } from "node:child_process";
import os from "node:os";
import { TRANSITIONS } from "../model.js";
import { buildFilmDoc, buildSceneDoc, filmTimeline, LOOKS, transitionInSec, VO_OFFSET, WHOOSH_SEC, whooshCues } from "./compose.js";
import { FFMPEG, renderComposition, run } from "./hyperframes.js";
import { sfxCues, type AudioCue } from "./sfx.js";
import { log, progress } from "../events.js";
import { speech } from "../speech.js";

const SCENE_CACHE = path.join(CACHE_DIR, "scenes");
/**
 * A real white flash for the "flash" transition: snaps to white in the first 30% of the transition, then the
 * next shot fades out of it (ffmpeg's fadewhite blends both shots with white and only reaches a flat grey).
 * P runs 1 -> 0; white is Y 235 / UV 128 in the yuv420p scene renders.
 */
const WHITE_FLASH =
  "custom:expr='if(gt(P,0.7),A+(if(eq(PLANE,0),235,128)-A)*(1-P)/0.3,if(eq(PLANE,0),235,128)*P/0.7+B*(1-P/0.7))'";
fs.mkdirSync(SCENE_CACHE, { recursive: true });

const sha = (s: string | Buffer) => crypto.createHash("sha256").update(s).digest("hex");
const fileHashCache = new Map<string, string>();
function fileHash(f: string) {
  const st = fs.statSync(f);
  const k = `${f}:${st.size}:${st.mtimeMs}`;
  if (!fileHashCache.has(k)) fileHashCache.set(k, sha(fs.readFileSync(f)));
  return fileHashCache.get(k)!;
}

/**
 * A synthesized "whoosh": band-limited pink noise with a fast swell and a long tail, panned
 * left to right. Generated once per project with ffmpeg; no sample library or licensing needed.
 */
export function ensureWhoosh(p: Project): string {
  const rel = "audio/whoosh.wav";
  const abs = path.join(projectDir(p.id), rel);
  if (fs.existsSync(abs)) return rel;
  fs.mkdirSync(path.dirname(abs), { recursive: true });
  const graph = [
    `anoisesrc=d=${WHOOSH_SEC}:c=pink:a=0.9:r=48000:seed=7`,
    "highpass=f=350",
    "lowpass=f=6000",
    "equalizer=f=1800:t=q:w=1.2:g=6",
    `afade=t=in:st=0:d=${(WHOOSH_SEC * 0.45).toFixed(2)}:curve=exp`,
    `afade=t=out:st=${(WHOOSH_SEC * 0.45).toFixed(2)}:d=${(WHOOSH_SEC * 0.55).toFixed(2)}:curve=qsin`,
    "aformat=channel_layouts=stereo",
    `stereotools=balance_out=0`,
    "volume=0.55",
  ].join(",");
  spawnSync(FFMPEG, ["-y", "-v", "error", "-f", "lavfi", "-i", graph, abs], { windowsHide: true });
  return rel;
}

/** Music arrangement from the story: each scene's purpose sets the energy of its section. */
export function musicCues(p: Project) {
  const tl = filmTimeline(p, transitionSec());
  const kindFor = (purpose: string) =>
    ({ hook: "intro", problem: "intro", reveal: "groove", demo: "drop", feature: "break", proof: "groove", cta: "outro" })[purpose] ?? "groove";
  const cues: Array<{ t: number; kind: string }> = [];
  p.scenes.forEach((s, i) => {
    const kind = kindFor(s.purpose);
    if (cues[cues.length - 1]?.kind !== kind) cues.push({ t: i === 0 ? 0 : tl[i].start, kind });
  });
  return { cues, duration: tl.length ? tl[tl.length - 1].end : 0, bpm: LOOKS[p.theme.look ?? "clean"].bpm };
}

const musicRel = (p: Project) => {
  // A track generated for this cut (MusicGen) replaces the procedural composer.
  if (p.musicTrack && fs.existsSync(path.join(projectDir(p.id), p.musicTrack.file))) return p.musicTrack.file;
  const { cues, duration, bpm } = musicCues(p);
  return `audio/music-${sha(JSON.stringify({ cues, d: duration.toFixed(2), bpm, v: 1 })).slice(0, 10)}.wav`;
};

/** Compose the music bed for the current cut if it isn't there yet (the sidecar takes ~20 s per minute). */
export async function ensureMusic(p: Project, signal?: AbortSignal): Promise<string | null> {
  if (!loadSettings().render.music || !p.scenes.length) return null;
  const rel = musicRel(p);
  const abs = path.join(projectDir(p.id), rel);
  if (fs.existsSync(abs)) return rel;
  const { cues, duration, bpm } = musicCues(p);
  log("music", `composing ${duration.toFixed(1)}s at ${bpm} bpm: ${cues.map((c) => `${c.kind}@${c.t.toFixed(1)}`).join(" ")}`, "info", p.id);
  const r = await speech.music(abs, duration, cues, signal, bpm);
  log("music", `composed in ${(r.ms / 1000).toFixed(1)}s`, "info", p.id);
  return rel;
}

/** Every render uses the configured frame rate (60 for smooth camera moves and dissolves). */
export const renderFps = (_quality: string) => loadSettings().render.fps;

export const transitionSec = () => {
  const r = loadSettings().render;
  return r.transition === "none" ? 0 : r.transitionSec;
};

/** Writes preview/index.html for the in-app player. Cheap; call after every change. */
export function writePreview(p: Project) {
  const fps = loadSettings().render.fps;
  const assets = new Map(p.assets.map((a) => [a.id, a]));
  const whoosh = ensureWhoosh(p);
  const music = loadSettings().render.music && p.scenes.length ? musicRel(p) : null;
  const { html, duration } = buildFilmDoc(p, {
    fps,
    transitionSec: transitionSec(),
    runtimeSrc: "/hf-runtime.js",
    assetUrl: (id) => (assets.has(id) ? `../${assets.get(id)!.file}` : null),
    audioUrl: (f) => `../${f}`,
    whooshUrl: `../${whoosh}`,
    musicUrl: music && fs.existsSync(path.join(projectDir(p.id), music)) ? `../${music}` : undefined,
    sfx: sfxCues(p, transitionSec()).map((c) => ({ url: `../${c.file}`, at: c.at, dur: c.dur, gain: c.gain })),
  });
  const dir = path.join(projectDir(p.id), "preview");
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, "index.html"), html);
  return { file: path.join(dir, "index.html"), duration };
}

/** Writes a render-ready copy of the full film (no runtime tag; the CLI injects its own). Used by review. */
export function writeFilmProject(p: Project) {
  const fps = loadSettings().render.fps;
  const dir = path.join(projectDir(p.id), "film");
  fs.rmSync(dir, { recursive: true, force: true });
  fs.mkdirSync(dir, { recursive: true });
  const assets = new Map(p.assets.map((a) => [a.id, a]));
  const { html, duration } = buildFilmDoc(p, {
    fps,
    transitionSec: transitionSec(),
    assetUrl: (id) => {
      const a = assets.get(id);
      if (!a) return null;
      const name = `asset-${a.id}${path.extname(a.file)}`;
      fs.copyFileSync(path.join(projectDir(p.id), a.file), path.join(dir, name));
      return name;
    },
    audioUrl: (f) => {
      const name = path.basename(f);
      fs.copyFileSync(path.join(projectDir(p.id), f), path.join(dir, name));
      return name;
    },
  });
  fs.writeFileSync(path.join(dir, "index.html"), html);
  return { dir, duration };
}

interface SceneJob {
  id: string;
  dir: string;
  mp4: string;
  cached: boolean;
}

/** Content-addressed scene builds: identical scene + settings => reuse the mp4. */
function prepareScenes(p: Project, quality: string): SceneJob[] {
  const s = loadSettings();
  const fps = renderFps(quality);
  const T = transitionSec();
  const assets = new Map(p.assets.map((a) => [a.id, a]));
  return p.scenes.map((scene, i) => {
    const used: Array<{ src: string; name: string }> = [];
    const html = buildSceneDoc(p, i, {
      fps,
      transitionSec: T,
      assetUrl: (id) => {
        const a = assets.get(id);
        if (!a) return null;
        const src = path.join(projectDir(p.id), a.file);
        const name = `asset-${fileHash(src).slice(0, 12)}${path.extname(a.file)}`;
        used.push({ src, name });
        return name;
      },
    });
    const key = sha([html, quality, fps, s.render.gpuEncode, ...used.map((u) => u.name)].join("|")).slice(0, 24);
    const dir = path.join(SCENE_CACHE, key);
    const mp4 = path.join(dir, "scene.mp4");
    const cached = fs.existsSync(mp4);
    if (!cached) {
      fs.mkdirSync(dir, { recursive: true });
      fs.writeFileSync(path.join(dir, "index.html"), html);
      for (const u of used) fs.copyFileSync(u.src, path.join(dir, u.name));
    }
    return { id: scene.id, dir, mp4, cached };
  });
}

async function pool<T>(items: T[], n: number, fn: (t: T, i: number) => Promise<void>) {
  let next = 0;
  await Promise.all(
    Array.from({ length: Math.min(n, items.length) }, async () => {
      while (next < items.length) {
        const i = next++;
        await fn(items[i], i);
      }
    }),
  );
}

/** One render per cache key at a time: an export started during a pre-render waits for those shots. */
const sceneInflight = new Map<string, Promise<void>>();

/** Parallel Chrome renders: each takes ~0.5-0.8 GB and a few cores, so size to what's free right now. */
function renderParallel(todo: number) {
  const freeGB = os.freemem() / 1e9;
  const byRam = Math.floor((freeGB - 1) / 0.8);
  const byCpu = Math.floor(os.cpus().length / 5);
  return Math.max(1, Math.min(todo, 4, byRam, byCpu));
}

function renderScene(j: SceneJob, quality: string, workers: number | "auto", signal?: AbortSignal): Promise<void> {
  if (fs.existsSync(j.mp4)) return Promise.resolve();
  const running = sceneInflight.get(j.mp4);
  if (running) return running;
  const s = loadSettings();
  const job = (async () => {
    const tmp = j.mp4.replace(/\.mp4$/, ".tmp.mp4");
    await renderComposition(j.dir, tmp, { quality, fps: renderFps(quality), workers, gpu: s.render.gpuEncode, signal });
    fs.renameSync(tmp, j.mp4);
  })().finally(() => sceneInflight.delete(j.mp4));
  sceneInflight.set(j.mp4, job);
  return job;
}

/** Render every shot into the cache in the background (no job lock): Export then only mixes. */
export async function prerenderScenes(p: Project) {
  const quality = loadSettings().render.quality;
  const jobs = prepareScenes(p, quality).filter((j) => !j.cached);
  const parallel = renderParallel(jobs.length);
  log("render", `pre-rendering ${jobs.length} shots, ${parallel} at a time`, "info", p.id);
  const w = loadSettings().render.workers;
  const workers = w === "auto" ? Math.max(1, Math.floor(4 / parallel)) : w;
  await pool(jobs, parallel, (j) => renderScene(j, quality, workers));
  log("render", `pre-render done (${jobs.length} shots)`, "info", p.id);
}

export async function renderFilm(p: Project, opts: { quality?: string; signal?: AbortSignal } = {}) {
  const s = loadSettings();
  const quality = opts.quality ?? s.render.quality;
  const draft = quality === "draft";
  const t0 = Date.now();
  const jobs = prepareScenes(p, quality);
  const todo = jobs.filter((j) => !j.cached);
  log("render", `${jobs.length} scenes, ${jobs.length - todo.length} cached, ${todo.length} to render (${quality})`, "info", p.id);

  let done = 0;
  progress(p.id, "render", todo.length ? `Rendering scenes 0/${todo.length}${jobs.length - todo.length ? ` (${jobs.length - todo.length} reused)` : ""}` : "All scenes reused from cache", 0.03);
  // Several scenes at once (Chrome start-up dominates short shots), sized to free RAM and cores.
  const parallel = renderParallel(todo.length);
  const workers = s.render.workers === "auto" ? Math.max(1, Math.floor(4 / parallel)) : s.render.workers;
  await pool(todo, parallel, async (j) => {
    await renderScene(j, quality, workers, opts.signal);
    done++;
    progress(p.id, "render", `Rendering scenes ${done}/${todo.length}`, 0.03 + (0.8 * done) / Math.max(1, todo.length));
  });

  // One ffmpeg pass: cross-fade the scenes (xfade), lay the narration on the same timeline,
  // and downscale drafts. Timing comes from filmTimeline(), exactly like the preview.
  progress(p.id, "render", "Composing music", 0.85);
  const T = transitionSec();
  const tl = filmTimeline(p, T);
  const total = tl.length ? tl[tl.length - 1].end : 0;
  const outDir = path.join(projectDir(p.id), "renders");
  fs.mkdirSync(outDir, { recursive: true });
  const final = path.join(outDir, `${p.name.replace(/[^\w-]+/g, "_").slice(0, 40) || "film"}_${draft ? "draft_" : ""}${Date.now()}.mp4`);

  const args = ["-y", "-v", "error"];
  jobs.forEach((j) => args.push("-i", j.mp4));
  const filters: string[] = [];
  let v = "[0:v]";
  if (jobs.length > 1 && T > 0) {
    for (let i = 1; i < jobs.length; i++) {
      const out = `[x${i}]`;
      const kind = TRANSITIONS[p.scenes[i].transition]?.xfade ?? "fade";
      filters.push(`${v}[${i}:v]xfade=transition=${kind === "fadewhite" ? WHITE_FLASH : kind}:duration=${transitionInSec(p, i, T).toFixed(3)}:offset=${tl[i].start.toFixed(3)}${out}`);
      v = out;
    }
  } else if (jobs.length > 1) {
    filters.push(`${jobs.map((_, i) => `[${i}:v]`).join("")}concat=n=${jobs.length}:v=1:a=0[xc]`);
    v = "[xc]";
  }
  const scale = draft ? `scale=-2:${s.render.draftHeight}:flags=lanczos,` : "";
  filters.push(`${v}${scale}format=yuv420p[vout]`);

  const film = p.audioStyle === "film";
  const abs = (f: string) => path.join(projectDir(p.id), f);
  // Voice bus: the narration (also the key that ducks the music).
  const voice: AudioCue[] = p.scenes
    .map((sc, i) => ({ sc, start: tl[i].start }))
    .filter((x) => x.sc.audio && fs.existsSync(abs(x.sc.audio.file)))
    .map((x) => ({ file: x.sc.audio!.file, at: x.start + VO_OFFSET, gain: film ? 1.6 : 1, dur: x.sc.audio!.duration }));
  // Effects bus: the generated sound design (footage clips are silent: online clips carry other people's music).
  const fx: AudioCue[] = sfxCues(p, T).filter((c) => fs.existsSync(abs(c.file)));
  if (!film) {
    const sw = whooshCues(p, T);
    if (sw.length) {
      const w = ensureWhoosh(p);
      sw.forEach((c) => fx.push({ file: w, at: c.at, gain: 0.8, dur: WHOOSH_SEC }));
    }
  }
  const all = [...voice, ...fx];
  all.forEach((c) => {
    if (c.ss !== undefined) args.push("-ss", c.ss.toFixed(3));
    if (c.t !== undefined) args.push("-t", c.t.toFixed(3));
    args.push("-i", abs(c.file));
  });
  const musicFile = await ensureMusic(p, opts.signal).catch((e) => {
    log("music", `skipped: ${(e as Error).message}`, "warn", p.id);
    return null;
  });
  const hasAudio = all.length > 0 || !!musicFile;
  const chain = (c: AudioCue, k: number, label: string) => {
    const ms = Math.round(c.at * 1000);
    const tempo = c.rate && c.rate !== 1 ? `atempo=${Math.max(0.5, Math.min(2, c.rate)).toFixed(3)},` : "";
    filters.push(`[${jobs.length + k}:a]aresample=48000,aformat=channel_layouts=stereo,${tempo}volume=${c.gain.toFixed(2)},adelay=${ms}|${ms},apad[${label}]`);
  };
  voice.forEach((c, k) => chain(c, k, `v${k}`));
  fx.forEach((c, k) => chain(c, voice.length + k, `f${k}`));
  // Trailer voice: tighter low end, presence, compression and a short slap-back for size.
  // Light slap-back only: more echo makes the narration hard to follow over engines and music.
  const voFx = film ? ",highpass=f=75,equalizer=f=160:t=q:w=1.1:g=3,equalizer=f=3200:t=q:w=1.4:g=3,acompressor=threshold=0.08:ratio=3.5:attack=8:release=180:makeup=1.4,aecho=0.9:0.6:38:0.08" : "";
  if (voice.length) filters.push(`${voice.map((_, k) => `[v${k}]`).join("")}amix=inputs=${voice.length}:normalize=0:duration=longest${voFx}[vox]`);
  if (fx.length) filters.push(`${fx.map((_, k) => `[f${k}]`).join("")}amix=inputs=${fx.length}:normalize=0:duration=longest[fxb]`);
  const parts: string[] = [];
  if (musicFile) {
    const mi = jobs.length + all.length;
    args.push("-i", abs(musicFile));
    const mv = s.render.musicVolume.toFixed(2);
    // A generated track ends wherever it ends: fade it out with the film.
    const fade = p.musicTrack ? `,afade=t=out:st=${Math.max(0, total - 1.8).toFixed(2)}:d=1.8` : "";
    filters.push(`[${mi}:a]aresample=48000,aformat=channel_layouts=stereo,volume=${mv}${fade}[mus]`);
    if (voice.length) {
      filters.push(fx.length ? `[vox]asplit=3[vk][vk2][vm]` : `[vox]asplit=2[vk][vm]`);
      filters.push(`[mus][vk]sidechaincompress=threshold=0.02:ratio=${film ? 10 : 8}:attack=20:release=400:makeup=1[duck]`);
      parts.push("[vm]", "[duck]");
    } else parts.push("[mus]");
  } else if (voice.length) {
    if (fx.length) {
      filters.push(`[vox]asplit=2[vk2][vm]`);
      parts.push("[vm]");
    } else parts.push("[vox]");
  }
  // Engines, impacts and whooshes dip under the narrator too (they masked it completely before).
  if (fx.length && voice.length) {
    filters.push(`[fxb][vk2]sidechaincompress=threshold=0.02:ratio=8:attack=15:release=350:makeup=1[fxd]`);
    parts.push("[fxd]");
  } else if (fx.length) parts.push("[fxb]");
  if (parts.length) filters.push(`${parts.join("")}amix=inputs=${parts.length}:normalize=0:duration=longest,loudnorm=I=${film ? -14 : -15}:TP=-1.5:LRA=11[aout]`);
  args.push("-filter_complex", filters.join(";"), "-map", "[vout]");
  if (hasAudio) args.push("-map", "[aout]", "-c:a", "aac", "-b:a", draft ? "128k" : "192k", "-ar", "48000");
  if (s.render.gpuEncode) args.push("-c:v", "h264_nvenc", "-preset", draft ? "p2" : "p6", "-cq", draft ? "30" : "19");
  else args.push("-c:v", "libx264", "-preset", draft ? "veryfast" : "medium", "-crf", draft ? "28" : "18");
  args.push("-movflags", "+faststart", "-t", total.toFixed(3), final);

  progress(p.id, "render", "Mixing voice, music and transitions", 0.9);
  const r = await run(FFMPEG, args, { signal: opts.signal });
  if (r.code !== 0) throw new Error(`assembly failed: ${r.stderr.slice(-1200)}`);

  const seconds = (Date.now() - t0) / 1000;
  progress(p.id, "render", "done", 1);
  log("render", `finished in ${seconds.toFixed(1)}s -> ${path.basename(final)} (${total.toFixed(1)}s film)`, "info", p.id);
  return { file: path.relative(projectDir(p.id), final).replace(/\\/g, "/"), seconds, rendered: todo.length, cached: jobs.length - todo.length };
}
