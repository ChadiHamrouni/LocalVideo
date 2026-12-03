import { z } from "zod";
import { loadSettings } from "./settings.js";
import { bus, log, type AppEvent } from "./events.js";

/**
 * Client for LocalReel's Python AI service (sidecar/ai, LangChain). Every model call - storyboard
 * writing, scene edits, vision review, captions and the chat agent - happens there. Node keeps the
 * deterministic parts: storage, block schemas, voice timing, preview and rendering.
 *
 * Long jobs stream NDJSON lines: {type:"progress"|"log"|"result"|"error", ...}. Progress and logs are
 * relayed to the UI event bus; aborting the request cancels the job on the Python side.
 */
const base = () => loadSettings().aiUrl.replace(/\/$/, "");

async function post<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  const r = await fetch(`${base()}${path}`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body), signal });
  const text = await r.text();
  if (!r.ok) {
    let msg = text;
    try {
      msg = JSON.parse(text).detail ?? text;
    } catch {
      /* plain text */
    }
    throw Object.assign(new Error(`AI service: ${typeof msg === "string" ? msg : JSON.stringify(msg)}`), { statusCode: r.status === 422 ? 400 : 502 });
  }
  return JSON.parse(text) as T;
}

async function job<T = unknown>(name: string, body: Record<string, unknown>, projectId: string, signal?: AbortSignal): Promise<T> {
  // Cancel stops the Python job at its next checkpoint (between model calls and tool steps).
  signal?.addEventListener("abort", () => void fetch(`${base()}/cancel/${projectId}`, { method: "POST" }).catch(() => {}), { once: true });
  let r: Response;
  try {
    r = await fetch(`${base()}/jobs/${name}`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ projectId, ...body }), signal });
  } catch (e) {
    if (signal?.aborted) throw e;
    throw new Error(`The AI service is not running (${base()}). Start it with "npm run dev:ai".`);
  }
  if (!r.ok || !r.body) throw new Error(`AI service ${r.status}: ${await r.text()}`);
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  let result: T | undefined;
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let nl: number;
    while ((nl = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, nl).trim();
      buf = buf.slice(nl + 1);
      if (!line) continue;
      const ev = JSON.parse(line);
      if (ev.type === "progress") bus.emit("event", { ts: Date.now(), kind: "progress", topic: ev.topic ?? name, message: ev.message, projectId, progress: ev.progress } satisfies AppEvent);
      else if (ev.type === "log") log(ev.topic ?? name, ev.message, ev.level ?? "info", projectId);
      else if (ev.type === "result") result = ev.data as T;
      else if (ev.type === "error") throw new Error(ev.message);
    }
  }
  if (signal?.aborted) throw new Error("cancelled");
  if (result === undefined) throw new Error(`AI job ${name} ended without a result`);
  return result;
}

export const BriefOut = z.object({
  product: z.string(),
  description: z.string(),
  features: z.array(z.string()),
  audience: z.string(),
  tone: z.string(),
  direction: z.string().default(""),
  request: z.string().default(""),
  cta: z.string().default(""),
  url: z.string().default(""),
  /** Colors and look picked for the subject (a full theme, merged under any theme the caller sent). */
  theme: z.record(z.string(), z.any()).default({}),
});

export const ai = {
  health: async () => {
    const r = await fetch(`${base()}/health`, { signal: AbortSignal.timeout(3000) });
    return (await r.json()) as { ok: boolean; langchain?: string; models?: string[] };
  },
  brief: (prompt: string, durationSec: number) => post<z.infer<typeof BriefOut>>("/brief", { prompt, durationSec }),
  visionReview: (image: string, message: string, signal?: AbortSignal) =>
    post<{ text_cut_off: boolean; overlapping: boolean; hard_to_read: boolean; mostly_empty: boolean; on_message: boolean; note: string }>("/vision/review", { image, message }, signal),
  /** OCR + CLIP judgments of sampled scene frames (no language model). */
  reviewFrames: (
    scenes: Array<{ id: string; frames: Array<{ t: number; path: string }>; settled: number; until: number; text: string; holds?: boolean }>,
    signal?: AbortSignal,
  ) =>
    post<{ scenes: Array<{ id: string; findings: Array<{ severity: "info" | "warning" | "error"; message: string }>; flagged: number | null;
      metrics?: { detail: number; motion: number | null; text: number; sim_prev?: number } }> }>(
      "/frames/review",
      { scenes },
      signal,
    ),
  /** One look at the video: a contact sheet and a verdict per scene from the vision model (sidecar media/look.py). */
  look: (projectId: string, frames?: Array<{ id: string; path: string }>, signal?: AbortSignal) =>
    post<{ verdicts: Array<{ n: number; id: string; problem: string; fix: string }>; overall: string; text: string }>("/look", { projectId, frames }, signal),
  /** CLIP vectors for texts and image files (one shared space). */
  /** What each template is for (descriptions and beat purposes live in the AI service), for the editor's template list. */
  templates: () => post<Record<string, { purposes?: string[]; description?: string }>>("/templates", {}),
  clipEmbed: (texts: string[], images: string[] = []) => post<{ texts: number[][]; images: number[][] }>("/clip/embed", { texts, images }),
  describe: (image: string, product: string, signal?: AbortSignal) => post<{ category: string; caption: string }>("/vision/describe", { image, product }, signal),
  storyboard: (projectId: string, signal?: AbortSignal) => job("storyboard", {}, projectId, signal),
  editScene: (projectId: string, sceneId: string, instruction: string, signal?: AbortSignal) => job("edit", { sceneId, instruction }, projectId, signal),
  regenerateScene: (projectId: string, sceneId: string, block: string | undefined, signal?: AbortSignal) => job("regenerate", { sceneId, block: block ?? null }, projectId, signal),
  autofixScene: (projectId: string, sceneId: string, signal?: AbortSignal) => job("autofix", { sceneId }, projectId, signal),
  chat: (projectId: string, signal?: AbortSignal) => job<{ reply: string; actions: string[] }>("chat", {}, projectId, signal),
};
