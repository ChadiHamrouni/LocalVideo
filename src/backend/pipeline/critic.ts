import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { ai } from "../ai.js";
import { projectDir } from "../paths.js";
import type { Issue } from "../model.js";
import { saveProject, withProject } from "../store.js";
import { check, FFMPEG, imageForVision, run } from "../render/hyperframes.js";
import { renderSceneClips, transitionSec, writeFilmProject, writePreview } from "../render/renderer.js";
import { filmTimeline } from "../render/compose.js";
import { checkTextLayout, describeLayout } from "../render/geometry.js";
import { getBlock } from "../catalog/blocks.js";
import { log, progress } from "../events.js";

/** Lint codes that describe editor ergonomics, not what the viewer sees. */
const IGNORED_CODES = new Set(["nested_structure_needs_subcomposition", "timeline_track_too_dense", "first_frame_empty"]);

/**
 * The critic, fastest first; no language model unless a fast check flags a frame:
 *  1. Page checks (full reviews): `hyperframes check` measures the DOM (overflow, overlap, contrast, unread lines,
 *     runtime errors). Free and never wrong about what the page lays out.
 *  2. Frame checks: every scene is rendered (the export's own cache) and sampled at 4 fps. The AI service reads the
 *     text on the settled frames with OCR (runs off the edge, overlaps, words never readable) and screens every
 *     frame with CLIP (placeholder boxes, blank frames); flicker is measured here from the pixels at full frame rate.
 *  3. Vision (optional): the VLM looks only at the frame a fast check flagged, one per flagged scene.
 * `scenes` limits the review to those scenes (and skips the page check, which runs over the whole film).
 */
export async function reviewProject(projectId: string, opts: { vision?: boolean; scenes?: string[]; signal?: AbortSignal } = {}) {
  const p0 = await withProject(projectId, (p) => p);
  const only = new Set(opts.scenes ?? []);
  const found = new Map<string, Issue[]>(p0.scenes.filter((s) => !only.size || only.has(s.id)).map((s) => [s.id, []]));
  const add = (id: string, source: Issue["source"], message: string, severity: Issue["severity"] = "warning") => found.get(id)?.push({ source, severity, message });
  const T = transitionSec();

  if (!only.size) {
    progress(projectId, "review", "running layout and contrast checks", 0.05);
    const { dir } = writeFilmProject(p0);
    const timeline = filmTimeline(p0, T);
    const report = await check(dir);
    let n = 0;
    for (const section of ["lint", "runtime", "layout", "contrast", "craft", "motion"]) {
      for (const f of report?.[section]?.findings ?? []) {
        if (IGNORED_CODES.has(f.code)) continue;
        // During a cross-fade two scenes are on screen by design; overlap there is not a bug.
        if (T > 0 && typeof f.time === "number" && timeline.some((t, i) => i > 0 && f.time >= t.start - 0.05 && f.time <= t.start + T + 0.05)) continue;
        const sel: string = f.selector ?? "";
        const bySel = sel.match(/#sc-([A-Za-z0-9]+)/)?.[1];
        const byTime = typeof f.time === "number" ? timeline.find((t) => f.time >= t.start && f.time < t.end)?.id : undefined;
        const sceneId = bySel ?? byTime;
        if (!sceneId || !found.has(sceneId)) continue;
        const severity = f.severity === "error" ? "error" : f.severity === "warning" ? "warning" : "info";
        add(sceneId, "check", String(f.message).replace(/;? ?see references\/[\w.]+\.?/g, "").slice(0, 300), severity);
        n++;
      }
    }
    log("review", `page check: ${n} finding(s)`, "info", projectId);
  }

  progress(projectId, "review", "rendering scenes", 0.3);
  const clips = await renderSceneClips(p0, [...found.keys()], {
    signal: opts.signal,
    onDone: (d, t) => progress(projectId, "review", `rendering scenes ${d}/${t}`, 0.3 + (0.35 * d) / t),
  });
  // Text layout from the pages themselves: every visible word's box at every 0.1 s, camera and entrances included.
  progress(projectId, "review", "checking text fits the frame", 0.66);
  try {
    const layout = await checkTextLayout(
      clips.map((c) => ({ id: c.id, file: path.join(path.dirname(c.mp4), "index.html"), length: c.length })),
      { signal: opts.signal, onError: (id, m) => log("review", `layout check skipped a scene: ${m}`, "warn", projectId) },
    );
    let n = 0;
    for (const [id, found] of layout) for (const f of found) {
      add(id, "frames", `${f.kind === "contrast" ? "Legibility" : "Layout"}: ${describeLayout(f)[0].toUpperCase()}${describeLayout(f).slice(1)}.`);
      n++;
    }
    log("review", `layout check: ${n} text problem(s) in ${layout.size} scene(s)`, "info", projectId);
  } catch (e) {
    if (opts.signal?.aborted) throw e;
    log("review", `layout check skipped: ${(e as Error).message}`, "warn", projectId);
  }
  progress(projectId, "review", "reading the frames", 0.7);
  const shotsDir = path.join(projectDir(projectId), "review");
  fs.rmSync(shotsDir, { recursive: true, force: true });
  const asks = [];
  for (const c of clips) {
    if (opts.signal?.aborted) throw new Error("cancelled");
    for (const t of flickers(c.mp4)) add(c.id, "frames", `Frames: a frame flickers at ${t.toFixed(2)}s (it differs from the frames on both sides).`);
    asks.push({
      id: c.id,
      frames: await sampleFrames(c.mp4, path.join(shotsDir, c.id)),
      // The layout is complete once entrances settle, until the scene starts to leave.
      settled: Math.min(Math.max(1.2, c.length * 0.4), c.length - 0.6),
      until: c.length - Math.max(0.4, T),
      text: visibleText(path.join(path.dirname(c.mp4), "index.html")),
      // A closing card or the last scene holds still on purpose: stillness is not a fault there.
      holds: p0.scenes[p0.scenes.length - 1]?.id === c.id || p0.scenes.some((s) => s.id === c.id && !!getBlock(s.block).closing),
    });
  }
  const judged = asks.length ? (await ai.reviewFrames(asks, opts.signal)).scenes : [];
  for (const j of judged) for (const f of j.findings) add(j.id, "frames", `Frames: ${f.message[0].toUpperCase()}${f.message.slice(1)}.`, f.severity);
  log("review", `frame check: ${judged.reduce((a, j) => a + j.findings.length, 0)} finding(s) in ${judged.length} scene(s)`, "info", projectId);
  // How the film reads as video, in one line: variety (mean similarity of consecutive scenes, lower is more varied),
  // and how many scenes are nearly empty, still after settling, or carry small text (sidecar media/helpers/quality.py).
  const m = judged.map((j) => j.metrics).filter((x): x is NonNullable<typeof x> => !!x);
  if (m.length) {
    const sims = m.map((x) => x.sim_prev).filter((x): x is number => typeof x === "number");
    const mean = sims.length ? sims.reduce((a, b) => a + b, 0) / sims.length : null;
    log("review", `film quality: variety ${mean === null ? "n/a" : mean.toFixed(2)} (scene-to-scene similarity), ${m.filter((x) => x.detail < 0.006).length} nearly empty, ` +
      `${m.filter((x) => x.motion !== null && x.motion < 0.8).length} still, ${m.filter((x) => x.text > 0 && x.text < 0.032).length} with small text, of ${m.length} scenes`, "info", projectId);
  }

  // One look at the whole film (a contact sheet of the frames sampled above, one vision call): what measurements
  // cannot judge (a dull, dark, cluttered or off-message scene, a repeat). Its verdicts sit beside the measured ones.
  // Full reviews only: an edit tool's one-scene frame check ran it too (a look per tool call, past the agent's cap).
  if (!opts.scenes?.length) try {
    progress(projectId, "review", "looking at the whole video", 0.78);
    const mid = asks.map((a) => {
      const inside = a.frames.filter((f) => f.t >= a.settled && f.t <= a.until);
      const pick = (inside.length ? inside : a.frames)[Math.floor((inside.length ? inside : a.frames).length / 2)];
      return { id: a.id, path: pick.path };
    });
    const seen = await ai.look(projectId, mid, opts.signal);
    for (const v of seen.verdicts) add(v.id, "vision", `Look: ${v.problem.replace("_", " ")}. ${v.fix[0]?.toUpperCase() ?? ""}${v.fix.slice(1)}`.trim());
    log("review", `look: ${seen.overall} (${seen.verdicts.length} scene(s) to fix)`, "info", projectId);
  } catch (e) {
    log("review", `look skipped: ${(e as Error).message}`, "warn", projectId);
  }

  const flagged = judged.filter((j) => j.flagged !== null);
  if (opts.vision !== false) {
    for (const [k, j] of flagged.entries()) {
      const s = p0.scenes.find((x) => x.id === j.id)!;
      const c = clips.find((x) => x.id === j.id)!;
      progress(projectId, "review", `looking closer at scene ${p0.scenes.indexOf(s) + 1} (${k + 1}/${flagged.length})`, 0.8 + (0.18 * k) / flagged.length);
      try {
        const still = path.join(shotsDir, j.id, "flagged.png");
        await run(FFMPEG, ["-y", "-v", "error", "-ss", j.flagged!.toFixed(2), "-i", c.mp4, "-frames:v", "1", still]);
        const v = await ai.visionReview(await imageForVision(still), s.message, opts.signal);
        if (v.text_cut_off) add(s.id, "vision", "Vision: text looks cut off.");
        if (v.overlapping) add(s.id, "vision", "Vision: elements overlap.");
        if (v.hard_to_read) add(s.id, "vision", "Vision: some text is hard to read.");
        if (v.mostly_empty) add(s.id, "vision", "Vision: frame looks mostly empty.", "info");
        if (!v.on_message) add(s.id, "vision", `Vision: visual may not match the message.${v.note ? " " + v.note : ""}`, "info");
      } catch (e) {
        log("review", `vision review of ${s.id} failed: ${(e as Error).message}`, "warn", projectId);
      }
    }
  }

  return withProject(projectId, (p) => {
    for (const s of p.scenes) {
      const fresh = found.get(s.id);
      if (fresh) s.issues = [...s.issues.filter((i) => i.source === "audio" || i.source === "validator"), ...fresh];
    }
    progress(projectId, "review", "done", 1);
    return saveProject(p);
  });
}

const SAMPLE_FPS = 4;

/** Frames of a rendered scene at SAMPLE_FPS, 640 px wide: what OCR and CLIP read. */
async function sampleFrames(mp4: string, dir: string) {
  fs.mkdirSync(dir, { recursive: true });
  const r = await run(FFMPEG, ["-y", "-v", "error", "-i", mp4, "-vf", `fps=${SAMPLE_FPS},scale=640:-2`, "-q:v", "3", path.join(dir, "f%04d.jpg")]);
  if (r.code !== 0) throw new Error(`frame sampling failed: ${r.stderr.slice(-300)}`);
  return fs
    .readdirSync(dir)
    .filter((f) => /^f\d+\.jpg$/.test(f))
    .sort()
    .map((f, k) => ({ t: k / SAMPLE_FPS, path: path.join(dir, f) }));
}

/**
 * Flicker: one or two frames that differ from the frames on both sides while those agree with each other (a
 * glitch, never motion). Mean change on 64x36 gray (0-255): across 439 rendered scenes the strongest such pattern
 * was 0.45, so a jump of 4 levels is far from anything a good render does. Times in seconds, at most 3.
 */
export function flickers(mp4: string): number[] {
  const W = 64, H = 36, px = W * H;
  const raw = spawnSync(FFMPEG, ["-v", "error", "-i", mp4, "-vf", `scale=${W}:${H},format=gray`, "-f", "rawvideo", "pipe:1"], { maxBuffer: 1 << 28, windowsHide: true }).stdout;
  const n = raw ? Math.floor(raw.length / px) : 0;
  const info = spawnSync(FFMPEG, ["-hide_banner", "-i", mp4], { encoding: "utf8", windowsHide: true }).stderr ?? "";
  const fps = Number(info.match(/([\d.]+) fps/)?.[1]) || 30;
  const d = (a: number, b: number) => {
    let s = 0;
    for (let k = 0; k < px; k++) s += Math.abs(raw[a * px + k] - raw[b * px + k]);
    return s / px;
  };
  const out: number[] = [];
  for (let f = 1; f + 1 < n; f++) {
    for (const w of [1, 2]) {
      if (f + w >= n) continue;
      const step = Math.min(d(f - 1, f), d(f + w - 1, f + w));
      const back = d(f - 1, f + w) <= 0.35 * step;
      const steady = w === 1 || d(f, f + 1) < 0.35 * step;
      if (step >= 4 && back && steady) {
        if (!out.length || f / fps - out[out.length - 1] > 0.5) out.push(f / fps);
        break;
      }
    }
  }
  return out.slice(0, 3);
}

/**
 * The text a scene's page draws: scripts, styles and markup removed. Every tag separates (code line numbers sit
 * in their own spans); words split into one span per letter drop out, as they should: OCR is only asked about
 * words of 3+ characters.
 */
export function visibleText(htmlFile: string): string {
  if (!fs.existsSync(htmlFile)) return "";
  return fs
    .readFileSync(htmlFile, "utf8")
    .replace(/<(script|style)[\s\S]*?<\/\1>/gi, " ")
    // Text marked data-nofit runs off the frame on purpose (marquee rows): it isn't text the frames must fit.
    .replace(/<(\w+)[^>]*\sdata-nofit[\s>][^<]*<\/\1>/g, " ")
    .replace(/<!--[\s\S]*?-->/g, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#(\d+);/g, (_, c) => String.fromCodePoint(Number(c)))
    .replace(/\s+/g, " ")
    .trim();
}

// ---------- perception: describe uploaded assets ----------
/** Caption every image that has no caption yet, including ones uploaded while this job runs. */
export async function describePending(projectId: string, signal?: AbortSignal) {
  const failed = new Set<string>();
  for (;;) {
    if (signal?.aborted) throw new Error("cancelled");
    const p = await withProject(projectId, (x) => x);
    const next = p.assets.find((a) => a.kind === "image" && !a.caption && !failed.has(a.id));
    if (!next) return p;
    progress(projectId, "describe", `describing ${next.id}`, 0.5);
    await describeAsset(projectId, next.id, signal).catch((e) => {
      failed.add(next.id);
      log("describe", `${next.id}: ${(e as Error).message}`, "warn", projectId);
    });
  }
}

export async function describeAsset(projectId: string, assetId: string, signal?: AbortSignal) {
  const p0 = await withProject(projectId, (p) => p);
  const a = p0.assets.find((x) => x.id === assetId);
  if (!a || a.kind !== "image") return p0;
  const img = await imageForVision(path.join(projectDir(projectId), a.file));
  const v = await ai.describe(img, p0.brief.product);
  return withProject(projectId, (p) => {
    const x = p.assets.find((y) => y.id === assetId);
    if (x) {
      x.caption = v.caption;
      x.category = v.category;
    }
    writePreview(p);
    return saveProject(p);
  });
}
