import fs from "node:fs";
import path from "node:path";
import { ai } from "../ai.js";
import { projectDir } from "../paths.js";
import type { Issue, Project } from "../model.js";
import { saveProject, withProject } from "../store.js";
import { check, imageForVision, snapshot } from "../render/hyperframes.js";
import { transitionSec, writeFilmProject, writePreview } from "../render/renderer.js";
import { filmTimeline } from "../render/compose.js";
import { log, progress } from "../events.js";

/** Lint codes that describe editor ergonomics, not what the viewer sees. */
const IGNORED_CODES = new Set(["nested_structure_needs_subcomposition", "timeline_track_too_dense", "first_frame_empty"]);

/**
 * Two-layer critic:
 *  1. Deterministic: `hyperframes check` (overflow, overlap, contrast, unread lines, runtime errors). Free and never wrong.
 *  2. Vision: one still per scene, and a small VLM answers yes/no questions (much more reliable than open critique).
 *     The model call runs in the Python AI service; capture and bookkeeping stay here.
 */
export async function reviewProject(projectId: string, opts: { vision?: boolean; signal?: AbortSignal } = {}) {
  const p0 = await withProject(projectId, (p) => p);
  const { dir } = writeFilmProject(p0);
  const timeline = filmTimeline(p0, transitionSec());
  const found = new Map<string, Issue[]>(p0.scenes.map((s) => [s.id, []]));

  progress(projectId, "review", "running layout and contrast checks", 0.1);
  const report = await check(dir);
  let n = 0;
  for (const section of ["lint", "runtime", "layout", "contrast", "craft", "motion"]) {
    for (const f of report?.[section]?.findings ?? []) {
      if (IGNORED_CODES.has(f.code)) continue;
      // During a cross-fade two scenes are on screen by design; overlap there is not a bug.
      const T = transitionSec();
      if (T > 0 && typeof f.time === "number" && timeline.some((t, i) => i > 0 && f.time >= t.start - 0.05 && f.time <= t.start + T + 0.05)) continue;
      const sel: string = f.selector ?? "";
      const bySel = sel.match(/#sc-([A-Za-z0-9]+)/)?.[1];
      const byTime = typeof f.time === "number" ? timeline.find((t) => f.time >= t.start && f.time < t.end)?.id : undefined;
      const sceneId = bySel ?? byTime;
      if (!sceneId || !found.has(sceneId)) continue;
      found.get(sceneId)!.push({
        source: "check",
        severity: f.severity === "error" ? "error" : f.severity === "warning" ? "warning" : "info",
        message: String(f.message).replace(/;? ?see references\/[\w.]+\.?/g, "").slice(0, 300),
      });
      n++;
    }
  }
  log("review", `deterministic check: ${n} finding(s)`, "info", projectId);

  if (opts.vision !== false) {
    progress(projectId, "review", "capturing frames", 0.4);
    // Look at each scene once its entrance animations have settled.
    const times = timeline.map((t) => t.start + Math.min(Math.max(1.6, (t.end - t.start) * 0.55), t.end - t.start - 0.5));
    const shotsDir = path.join(projectDir(projectId), "review");
    const frames = await snapshot(dir, times, shotsDir);
    for (let i = 0; i < p0.scenes.length; i++) {
      const s = p0.scenes[i];
      const img = frames[i] && fs.existsSync(frames[i]) ? await imageForVision(frames[i]) : null;
      if (!img) continue;
      progress(projectId, "review", `looking at scene ${i + 1}/${p0.scenes.length}`, 0.45 + (0.5 * i) / p0.scenes.length);
      try {
        const v = await ai.visionReview(img, s.message, opts.signal);
        const add = (message: string, severity: Issue["severity"] = "warning") =>
          found.get(s.id)!.push({ source: "vision", severity, message });
        if (v.text_cut_off) add("Vision: text looks cut off.");
        if (v.overlapping) add("Vision: elements overlap.");
        if (v.hard_to_read) add("Vision: some text is hard to read.");
        if (v.mostly_empty) add("Vision: frame looks mostly empty.", "info");
        if (!v.on_message) add(`Vision: visual may not match the message.${v.note ? " " + v.note : ""}`, "info");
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
  const v = await ai.describe(img, p0.brief.product, signal);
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
