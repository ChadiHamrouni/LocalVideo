import { z } from "zod";

export const Aspect = z.enum(["16:9", "9:16", "1:1"]);
export type Aspect = z.infer<typeof Aspect>;

export const ASPECT_SIZE: Record<Aspect, { width: number; height: number }> = {
  "16:9": { width: 1920, height: 1080 },
  "9:16": { width: 1080, height: 1920 },
  "1:1": { width: 1080, height: 1080 },
};

export const Brief = z.object({
  /** How this video should go (structure, pacing, mood), written by the planner from the user's request. */
  direction: z.string().default(""),
  /** The user's own request, word for word: the source of every fact the video states. */
  request: z.string().default(""),
  product: z.string().min(1),
  description: z.string().min(1),
  features: z.array(z.string()).default([]),
  audience: z.string().default("developers"),
  tone: z.string().default("confident, energetic, concise"),
  cta: z.string().default(""),
  url: z.string().default(""),
  durationSec: z.number().int().min(10).max(180).default(30),
  /** false = no narration: on-screen text and music carry the video, scenes are timed by `hold`. */
  voiceover: z.boolean().default(true),
});
export type Brief = z.infer<typeof Brief>;

export const Theme = z.object({
  background: z.string().default("#05090c"),
  surface: z.string().default("#0f171d"),
  text: z.string().default("#f5f5fa"),
  muted: z.string().default("#9fb0bb"),
  primary: z.string().default("#22d3ee"),
  accent: z.string().default("#a5f3fc"),
  font: z.string().default("Inter"),
  monoFont: z.string().default("JetBrains Mono"),
  /** Strength of the ambient background glow, 0 (flat) to 1 (vivid). */
  glow: z.number().min(0).max(1).default(0.55),
  /** Whole-film visual style: grade, overlays, typography and music tempo. See LOOKS. */
  /** The look's id (sidecar/ai/prompts/looks.json); the renderer draws the ones it knows, others as "clean". */
  look: z.string().default("clean"),
  /** Design preset: typeface pairing, background system and entrances (render/design.ts). "" = the classic dark style. */
  design: z.string().default(""),
  /** Light or dark page: templates draw lines, cards and glass in the text's ink color (--ink). */
  mode: z.enum(["dark", "light"]).default("dark"),
});
export type Theme = z.infer<typeof Theme>;

export const Asset = z.object({
  id: z.string(),
  file: z.string(), // relative to project dir
  kind: z.enum(["image", "video"]),
  width: z.number().optional(),
  height: z.number().optional(),
  /** Filled by the vision model. */
  caption: z.string().default(""),
  category: z.string().default(""),
  /** Provenance (credit line shown on screen, source, license), kept with the project. */
  credit: z.string().default(""),
  source: z.string().default(""),
  license: z.string().default(""),
  /** Video clips: whether the file carries an audio track (engine sound etc.), mixed into film exports. */
  hasAudio: z.boolean().default(false),
});
export type Asset = z.infer<typeof Asset>;

export const Word = z.object({ word: z.string(), start: z.number(), end: z.number() });

export const Narration = z.object({
  file: z.string(), // relative to project dir
  duration: z.number(),
  textHash: z.string(),
  words: z.array(Word).default([]),
  transcript: z.string().default(""),
  wer: z.number().optional(),
});
export type Narration = z.infer<typeof Narration>;

export const Issue = z.object({
  /** check: page layout and timing checks; frames: OCR/CLIP/pixel checks of rendered frames; vision: the VLM. */
  source: z.enum(["validator", "check", "frames", "vision", "audio"]),
  severity: z.enum(["info", "warning", "error"]),
  message: z.string(),
});
export type Issue = z.infer<typeof Issue>;

/**
 * How a scene enters (ignored for the first scene). `xfade` is the ffmpeg transition used for the
 * export; the live preview approximates it with CSS. `sec` is the transition length (null = the
 * dissolve length from Settings). `sfx` adds a whoosh at the cut.
 */
export const TRANSITIONS = {
  /** Modern default: outgoing drifts forward + defocuses, incoming settles from soft focus, cross-dissolve. */
  blur: { xfade: "fade", sec: null, sfx: false },
  fade: { xfade: "fade", sec: null, sfx: false },
  "fade-black": { xfade: "fadeblack", sec: 0.8, sfx: false },
  zoom: { xfade: "zoomin", sec: 0.45, sfx: false },
  swoosh: { xfade: "slideleft", sec: 0.45, sfx: false },
  /** Hard cut (two frames, so the timeline math stays uniform). */
  cut: { xfade: "fade", sec: 0.034, sfx: false },
  flash: { xfade: "fadewhite", sec: 0.28, sfx: false },
  "whip-left": { xfade: "smoothleft", sec: 0.26, sfx: true },
  "whip-right": { xfade: "smoothright", sec: 0.26, sfx: true },
  "whip-up": { xfade: "smoothup", sec: 0.26, sfx: true },
  "blur-cut": { xfade: "hblur", sec: 0.3, sfx: false },
  pixel: { xfade: "pixelize", sec: 0.45, sfx: false },
  glitch: { xfade: "hlslice", sec: 0.22, sfx: false },
  circle: { xfade: "circleopen", sec: 0.5, sfx: false },
  radial: { xfade: "radial", sec: 0.45, sfx: false },
  wipe: { xfade: "wipeleft", sec: 0.35, sfx: false },
  squeeze: { xfade: "squeezeh", sec: 0.35, sfx: false },
  cover: { xfade: "coverleft", sec: 0.35, sfx: false },
  diagonal: { xfade: "diagtl", sec: 0.45, sfx: false },
  wind: { xfade: "hlwind", sec: 0.4, sfx: false },
  /** A smooth cross-dissolve (ffmpeg's own "dissolve" is a noisy pixel dither). */
  dissolve: { xfade: "fade", sec: 0.4, sfx: false },
} as const;
export type TransitionId = keyof typeof TRANSITIONS;
export const TRANSITION_IDS = Object.keys(TRANSITIONS) as [TransitionId, ...TransitionId[]];

export const Scene = z.object({
  transition: z.preprocess((v) => (v === "swoosh-up" ? "blur" : v), z.enum(TRANSITION_IDS).default("blur")),
  id: z.string(),
  /** What the beat does (the AI service's labels, sidecar/ai/agents/helpers/director.py). */
  purpose: z.string(),
  message: z.string(),
  /** What the viewer sees in this beat, as the director imagined it (used to find a visual). */
  visual: z.string().default(""),
  block: z.string(),
  props: z.record(z.string(), z.any()),
  narration: z.string().default(""),
  audio: Narration.optional(),
  duration: z.number().default(4),
  issues: z.array(Issue).default([]),
  locked: z.boolean().default(false),
  /** Minimum seconds on screen (used when there is no voice-over to time the scene). */
  hold: z.number().min(0).max(20).default(0),
  /** Film mode: the narration line keeps playing over the following shots instead of stretching this one. */
  voSpill: z.boolean().default(false),
});
export type Scene = z.infer<typeof Scene>;

export const ChatMessage = z.object({
  role: z.enum(["user", "assistant"]),
  content: z.string(),
  ts: z.number(),
  /** What the assistant actually did, e.g. ["Edited scene 3", "Deleted scene 5"]. */
  actions: z.array(z.string()).default([]),
  pending: z.boolean().optional(),
});
export type ChatMessage = z.infer<typeof ChatMessage>;

export const Project = z.object({
  id: z.string(),
  name: z.string(),
  createdAt: z.number(),
  updatedAt: z.number(),
  aspect: Aspect.default("16:9"),
  brief: Brief,
  theme: Theme,
  assets: z.array(Asset).default([]),
  scenes: z.array(Scene).default([]),
  status: z.enum(["draft", "planning", "voicing", "ready", "rendering", "error"]).default("draft"),
  lastRender: z.object({ file: z.string(), at: z.number(), seconds: z.number() }).optional(),
  /** Film mode: generated sound design (impacts, whooshes, a sub-bass drop), clip audio and a treated trailer voice. */
  audioStyle: z.enum(["plain", "film"]).default("plain"),
  /** A music track made for this cut (e.g. MusicGen), used instead of the procedural composer. */
  musicTrack: z.object({ file: z.string(), bpm: z.number(), offset: z.number().default(0) }).optional(),
  /** Which of the procedural composer's tracks plays (key and chord progressions; 0 = the look's first). */
  musicVariant: z.number().int().min(0).default(0),
  /** Narrator override for this project (the Settings voice otherwise). */
  narrator: z.object({ voice: z.string(), speed: z.number().min(0.5).max(2) }).optional(),
  /** The project's conversation with the editing assistant; replayed to the model for context. */
  chat: z.array(ChatMessage).default([]),
});
export type Project = z.infer<typeof Project>;
