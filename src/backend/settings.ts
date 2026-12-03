import fs from "node:fs";
import { z } from "zod";
import { CONFIG } from "./config.js";
import { SETTINGS_FILE } from "./paths.js";

/**
 * Every model is chosen per *role*, never hard-coded. Swap any role to any
 * Ollama model or any OpenAI-compatible server (llama.cpp, vLLM, LM Studio, a cloud API).
 * Types and limits only: every default value comes from localreel.config.json (`defaults`).
 */
export const MIN_CTX = 8192;

export const RoleConfig = z.object({
  provider: z.enum(["ollama", "openai"]),
  model: z.string().min(1),
  /** Only for provider=openai (e.g. http://127.0.0.1:8080/v1). Ollama uses settings.ollamaUrl. */
  baseUrl: z.string().optional(),
  apiKey: z.string().optional(),
  temperature: z.number().min(0).max(2),
  /**
   * Ollama context size sent with every call (Ollama's `num_ctx`; it overrides the Ollama app's own setting).
   * 0 = send none, so the Ollama app's "Context length" decides. Otherwise at least MIN_CTX: the assistant's
   * tools and chat history need it. Roles on the same Ollama model share one size (see sharedContext).
   */
  numCtx: z.preprocess((n) => (typeof n === "number" && n > 0 ? Math.max(n, MIN_CTX) : n), z.number().int().min(0)),
  /** Reasoning mode for models that support it. Off = much faster structured calls. */
  think: z.boolean(),
  keepAlive: z.string(),
});
export type RoleConfig = z.infer<typeof RoleConfig>;

export const ROLE_IDS = ["planner", "router", "vision"] as const;
export type RoleId = (typeof ROLE_IDS)[number];

export const ROLE_INFO: Record<RoleId, { label: string; help: string; needs: string[] }> = {
  planner: {
    label: "Planner / writer",
    help: "Outlines the story and fills scene content. Biggest model you can fit.",
    needs: ["completion"],
  },
  router: {
    label: "Router (fast)",
    help: "Small, quick decisions such as picking a scene template.",
    needs: ["completion"],
  },
  vision: {
    label: "Vision",
    help: "Describes your screenshots and reviews rendered frames. Needs image input.",
    needs: ["vision"],
  },
};

export const Settings = z.object({
  ollamaUrl: z.string(),
  sidecarUrl: z.string(),
  /** Python AI service (LangChain): storyboard writing, edits, vision review and the chat agent. */
  aiUrl: z.string(),
  roles: z.object({
    planner: RoleConfig,
    router: RoleConfig,
    vision: RoleConfig,
  }),
  speech: z.object({
    stt: z.object({
      provider: z.string(),
      model: z.string(),
    }),
    tts: z.object({
      provider: z.string(),
      voice: z.string(),
      speed: z.number().min(0.5).max(2),
      lang: z.string(),
    }),
    /** Re-transcribe generated narration and flag lines whose word error rate exceeds this. */
    verifyNarration: z.boolean(),
    maxWer: z.number().min(0).max(1),
  }),
  render: z.object({
    fps: z.number().int().min(12).max(60),
    quality: z.enum(["draft", "standard", "looks", "high"]),
    workers: z.union([z.literal("auto"), z.number().int().min(1).max(24)]),
    gpuEncode: z.boolean(),
    /** Scene-to-scene transition: identical in the live preview (CSS) and the export (ffmpeg xfade). */
    transition: z.enum(["fade", "none"]),
    transitionSec: z.number().min(0.2).max(1.5),
    /** Generated music bed under the voice-over (ducked automatically while someone speaks). */
    music: z.boolean(),
    musicVolume: z.number().min(0).max(1),
    /**
     * Soundtracks come from the built-in composer (music written in code: exact tempo, cuts on the beat, seconds to
     * render). MusicGen stays available but off by default: on CPU its long tracks drift and sound scratchy.
     * A stronger model (e.g. ACE-Step 1.5) is a future decision.
     */
    musicEngine: z.enum(["musicgen", "procedural"]),
    /** Drafts are downscaled to this height for fast, small validation files. */
    draftHeight: z.number().int().min(240).max(1080),
    /** Render a new film's shots in the background right away, so Export only has to mix. */
    prerender: z.boolean(),
    /** Use an installed Chrome instead of letting HyperFrames download one. */
    browserPath: z.string().optional(),
  }),
  llm: z.object({
    maxRetries: z.number().int().min(0).max(5),
  }),
  assistant: z
    .object({
      /** Reject scenes whose numbers aren't in the brief. Off: the user vouches for the facts. */
      strictFacts: z.boolean(),
    })
    ,
});
export type Settings = z.infer<typeof Settings>;

/** What a fresh install starts with: localreel.config.json's `defaults`, checked against the schema at startup. */
export const DEFAULT_SETTINGS: Settings = Settings.parse(CONFIG.defaults);

let cached: Settings | null = null;

/** Service URLs the app that started this backend chose (packaged app: its own ports). They win over saved settings. */
function withEnvUrls(s: Settings): Settings {
  const e = process.env;
  return {
    ...s,
    ...(e.LOCALREEL_SIDECAR_URL ? { sidecarUrl: e.LOCALREEL_SIDECAR_URL } : {}),
    ...(e.LOCALREEL_AI_URL ? { aiUrl: e.LOCALREEL_AI_URL } : {}),
  };
}

/** The reverse, for saving: URLs that came from the environment are never written into the user's settings. */
function withoutEnvUrls(s: Settings): Settings {
  const e = process.env;
  return {
    ...s,
    ...(e.LOCALREEL_SIDECAR_URL ? { sidecarUrl: DEFAULT_SETTINGS.sidecarUrl } : {}),
    ...(e.LOCALREEL_AI_URL ? { aiUrl: DEFAULT_SETTINGS.aiUrl } : {}),
  };
}

export function loadSettings(): Settings {
  if (cached) return cached;
  if (fs.existsSync(SETTINGS_FILE)) {
    try {
      const raw = JSON.parse(fs.readFileSync(SETTINGS_FILE, "utf8"));
      cached = withEnvUrls(sharedContext(Settings.parse(deepMerge(structuredClone(DEFAULT_SETTINGS), raw))));
      return cached;
    } catch (e) {
      console.warn("[settings] invalid settings.json, using defaults:", e);
    }
  }
  cached = withEnvUrls(DEFAULT_SETTINGS);
  return cached;
}

/** Only what differs from the defaults is saved, so later changes to localreel.config.json still reach this user. */
function overrides(value: any, base: any): any {
  if (value && typeof value === "object" && !Array.isArray(value) && base && typeof base === "object" && !Array.isArray(base)) {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value)) {
      const d = overrides(v, base[k]);
      if (d !== undefined) out[k] = d;
    }
    return Object.keys(out).length ? out : undefined;
  }
  return JSON.stringify(value) === JSON.stringify(base) ? undefined : value;
}

export function saveSettings(patch: unknown): Settings {
  const changed = Object.entries((patch as any)?.roles ?? {}).find(([, r]: [string, any]) => r && ("numCtx" in r || "model" in r || "provider" in r));
  const next = sharedContext(Settings.parse(deepMerge(structuredClone(loadSettings()), patch)), changed?.[0] as RoleId | undefined, "numCtx" in ((changed?.[1] as any) ?? {}));
  fs.writeFileSync(SETTINGS_FILE, JSON.stringify(overrides(withoutEnvUrls(next), DEFAULT_SETTINGS) ?? {}, null, 2));
  cached = next;
  return next;
}

/**
 * Ollama loads a model at ONE context size and reloads it whenever a call asks for another, so roles on the same
 * Ollama model always share one size. The role just edited sets it for its model when its size was what changed;
 * a role that moved onto a model takes the size the model's other roles already use. Otherwise (loading an old
 * file) the largest size wins: it's what those roles were really running at.
 */
function sharedContext(s: Settings, edited?: RoleId, ctxEdited = false): Settings {
  const roles = structuredClone(s.roles);
  const ollama = ROLE_IDS.filter((id) => roles[id].provider === "ollama");
  for (const model of new Set(ollama.map((id) => roles[id].model))) {
    const ids = ollama.filter((id) => roles[id].model === model);
    const others = ids.filter((id) => id !== edited);
    const sizes = ids.map((id) => roles[id].numCtx);
    let size = sizes.includes(0) && sizes.every((n) => n === 0) ? 0 : Math.max(...sizes);
    if (edited && ids.includes(edited)) size = ctxEdited || !others.length ? roles[edited].numCtx : roles[others[0]].numCtx;
    for (const id of ids) roles[id].numCtx = size;
  }
  return { ...s, roles };
}

function deepMerge(base: any, patch: any): any {
  if (patch === null || typeof patch !== "object" || Array.isArray(patch)) return patch ?? base;
  const out = { ...(base ?? {}) };
  for (const [k, v] of Object.entries(patch)) {
    out[k] = v && typeof v === "object" && !Array.isArray(v) ? deepMerge(base?.[k], v) : v;
  }
  return out;
}
