import { z } from "zod";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { BLOCKS, getBlock } from "../catalog/blocks.js";
import type { Project, Scene, TransitionId } from "../model.js";
import { saveProject, withProject } from "../store.js";
import { projectDir } from "../paths.js";
import { forSpeech, speech, wer } from "../speech.js";
import { loadSettings } from "../settings.js";
import { log, progress } from "../events.js";
import { writePreview } from "../render/renderer.js";
import { ai } from "../ai.js";

/**
 * The deterministic half of scene production: block schemas and checks, timing, and voice-over.
 * Everything that calls a language model lives in the Python AI service (sidecar/ai).
 */

const WORDS_PER_SEC = 2.5;
const sha8 = (s: string) => crypto.createHash("sha256").update(s).digest("hex").slice(0, 8);
const wordCount = (s: string) => s.trim().split(/\s+/).filter(Boolean).length;

/** zod -> JSON Schema, trimmed to what local constrained decoders handle well. */
export function toModelSchema(schema: z.ZodTypeAny): object {
  const js = z.toJSONSchema(schema, { target: "draft-7", io: "input", unrepresentable: "any" }) as Record<string, unknown>;
  delete js.$schema;
  return js;
}

/** The templates' structure for the AI service: JSON Schema of props (types, limits, required fields) and flags. What
 * a template means, its wording and examples live in the AI service (sidecar/ai/prompts/templates.json). */
export const blockCatalog = () =>
  BLOCKS.filter((b) => !b.internal).map((b) => ({ id: b.id, name: b.name, schema: toModelSchema(b.schema), closing: !!b.closing, numbers: !!b.numbers, media: b.media ?? [], film: !!b.film }));

/** The template list for the editor: ids and labels here; which beats each suits comes from the AI service. */
export async function catalogInfo() {
  let meaning: Record<string, { purposes?: string[]; description?: string }> = {};
  try {
    meaning = await ai.templates();
  } catch {
    meaning = {}; // AI service down: the editor still lists every template, just ungrouped
  }
  return BLOCKS.filter((b) => !b.internal).map((b) => ({ id: b.id, name: b.name, purposes: meaning[b.id]?.purposes ?? [], description: meaning[b.id]?.description ?? "" }));
}

/**
 * Validate model-written props for a block: schema parse, deterministic repair, the block's own rules,
 * asset references, and links/buttons forced from the brief. Returns repaired props and readable errors
 * (the AI service feeds the errors back to the model on retry).
 */
export function checkBlockProps(p: Project, blockId: string, raw: unknown): { props: unknown; errors: string[] } {
  const block = getBlock(blockId);
  const parsed = block.schema.safeParse(raw);
  if (!parsed.success) return { props: raw, errors: parsed.error.issues.slice(0, 6).map((i) => `${i.path.join(".") || "(root)"}: ${i.message}`) };
  let props: any = block.repair ? block.repair(parsed.data) : parsed.data;
  if (blockId === "cta-outro") props = { ...props, url: p.brief.url, button: p.brief.cta && p.brief.cta.length <= 22 ? p.brief.cta : "" };
  const errors = block.validate ? block.validate(props) : [];
  const assetIds = new Set(p.assets.map((a) => a.id));
  if (props.asset !== undefined && props.asset !== "none" && !assetIds.has(props.asset)) errors.push(`asset "${props.asset}" does not exist; use one of [${[...assetIds].join(", ")}] or "none"`);
  if (props.logo && !p.assets.some((a) => a.id === props.logo && a.kind === "image")) errors.push(`logo "${props.logo}" is not an image in the asset list; use an image asset id or ""`);
  return { props, errors };
}

/** Editing grammar in code: soft blur dissolves throughout, the close dips to black. */
/** How a new scene enters when the caller did not say: a plain cross-fade. Choosing transitions is the AI service's
 * job (per look, sidecar/ai/prompts/looks.json); Node makes no creative choice of its own. */
export function autoTransition(): TransitionId {
  return "fade";
}

// ---------- durations ----------
export function sceneDuration(s: Pick<Scene, "block" | "props" | "narration" | "audio"> & { hold?: number; voSpill?: boolean }) {
  const block = getBlock(s.block);
  const visual = block.minDuration(s.props as any);
  // Breathing room after the line; a cross-fade overlaps the next scene, so add its length back.
  const pad = 0.75 + (loadSettings().render.transition === "none" ? 0 : loadSettings().render.transitionSec * 0.6);
  const spoken = s.voSpill ? 0 : s.audio ? s.audio.duration + pad : s.narration ? wordCount(s.narration) / WORDS_PER_SEC + pad : 0;
  // Shots in a music-cut edit are short (hold set by the director); everything else gets at least 2.5 s.
  return Math.round(Math.min(16, Math.max(s.hold ? 0.4 : 2.5, visual, spoken, s.hold ?? 0)) * 100) / 100;
}

// ---------- voice + listen back ----------
type Line = NonNullable<Scene["audio"]>;
const lineHash = (p: Project, text: string) => {
  const t = { ...loadSettings().speech.tts, ...(p.narrator ? { voice: p.narrator.voice, speed: p.narrator.speed } : {}) };
  return sha8([forSpeech(text), t.provider, t.voice, t.speed, t.lang].join("|"));
};
const inflight = new Map<string, Promise<Line>>();

/**
 * One narration line: synthesized, listened back (word timings + error rate), cached on disk by
 * text + voice. Anything can record lines ahead of time (the film graph does it in parallel with
 * footage and music); scenes using the same line later get the recording instantly.
 */
export function synthLine(p: Project, text: string, signal?: AbortSignal): Promise<Line> {
  const textHash = lineHash(p, text);
  const rel = `audio/tts-${textHash}.wav`;
  const abs = path.join(projectDir(p.id), rel);
  const metaAbs = abs.replace(/\.wav$/, ".json");
  if (fs.existsSync(abs) && fs.existsSync(metaAbs)) return Promise.resolve(JSON.parse(fs.readFileSync(metaAbs, "utf8")));
  const key = `${p.id}:${textHash}`;
  if (!inflight.has(key)) {
    const job = (async (): Promise<Line> => {
      const settings = loadSettings();
      const tts = await speech.tts(text, abs, signal, p.narrator);
      log("tts", `"${text.slice(0, 40)}": ${tts.duration.toFixed(2)}s audio in ${tts.ms}ms`, "info", p.id);
      let words: Array<{ word: string; start: number; end: number }> = [];
      let transcript = "";
      let score: number | undefined;
      if (settings.speech.verifyNarration) {
        try {
          const stt = await speech.stt(abs, signal);
          words = stt.words;
          transcript = stt.text;
          score = wer(text, stt.text);
        } catch (e) {
          log("stt", `listen-back skipped (${(e as Error).message})`, "warn", p.id);
        }
      }
      const line: Line = { file: rel, duration: tts.duration, textHash, words, transcript, wer: score };
      fs.writeFileSync(metaAbs, JSON.stringify(line));
      return line;
    })().finally(() => inflight.delete(key));
    inflight.set(key, job);
  }
  return inflight.get(key)!;
}

export async function voiceScene(p: Project, s: Scene, signal?: AbortSignal): Promise<Scene> {
  const settings = loadSettings();
  if (!s.narration.trim()) return { ...s, audio: undefined, duration: sceneDuration({ ...s, audio: undefined }) };
  const textHash = lineHash(p, s.narration);
  if (s.audio?.textHash === textHash && fs.existsSync(path.join(projectDir(p.id), s.audio.file))) return s;
  const audio = await synthLine(p, s.narration, signal);
  const issues = s.issues.filter((i) => i.source !== "audio");
  if (audio.wer !== undefined && audio.wer > settings.speech.maxWer)
    issues.push({
      source: "audio",
      severity: "warning",
      message: `Voice-over may be mispronounced (heard: "${audio.transcript}"). Try rephrasing or spelling names phonetically.`,
    });
  const next = { ...s, audio, issues };
  return { ...next, duration: sceneDuration(next) };
}

export async function voiceProject(projectId: string, signal?: AbortSignal) {
  return withProject(projectId, async (p) => {
    p.status = "voicing";
    saveProject(p);
    for (let i = 0; i < p.scenes.length; i++) {
      p.scenes[i] = await voiceScene(p, p.scenes[i], signal);
      progress(p.id, "voice", `voiced ${i + 1}/${p.scenes.length}`, (i + 1) / p.scenes.length);
    }
    p.status = "ready";
    writePreview(p);
    return saveProject(p);
  });
}
