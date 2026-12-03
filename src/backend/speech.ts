import { loadSettings } from "./settings.js";

async function call<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const url = `${loadSettings().sidecarUrl}${path}`;
  const res = await fetch(url, {
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? undefined : { "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
  if (!res.ok) throw new Error(`sidecar ${path} ${res.status}: ${await res.text()}`);
  return (await res.json()) as T;
}

export interface TtsResult {
  path: string;
  duration: number;
  sample_rate: number;
  ms: number;
}
export interface SttResult {
  text: string;
  words: Array<{ word: string; start: number; end: number }>;
  duration: number;
  ms: number;
}

/**
 * Pronunciation fixes applied only to the text sent to the voice engine (on-screen text and the
 * listen-back comparison keep the original). Heteronyms are resolved from context.
 */
const PRONUNCIATIONS: Array<[RegExp, string]> = [
  // "live" as in on-air (adjective/adverb) -> "lyve"; leave the verb ("we live here") alone.
  [/\blive\b(?=\s*(?:[.,!?;:]|$|\s+(?:preview|previews|stream|streaming|demo|edit|editing|update|updates|view|audio|video|feed|captions?|coding|event|events|action|reload)\b))/gi, "lyve"],
  [/\b1080p\b/gi, "ten-eighty p"],
];
export function forSpeech(text: string): string {
  return PRONUNCIATIONS.reduce((t, [re, rep]) => t.replace(re, rep), text);
}

export const speech = {
  health: () => call<{ ok: boolean; loaded: string[] }>("/health"),
  providers: () => call<{ stt: unknown[]; tts: unknown[] }>("/providers"),
  tts(text: string, outPath: string, signal?: AbortSignal, narrator?: { voice: string; speed: number }) {
    const t = { ...loadSettings().speech.tts, ...(narrator ?? {}) };
    return call<TtsResult>("/tts", { text: forSpeech(text), out_path: outPath, provider: t.provider, voice: t.voice, speed: t.speed, lang: t.lang }, signal);
  },
  music(outPath: string, duration: number, cues: Array<{ t: number; kind: string }>, signal?: AbortSignal, bpm = 104, style = "clean", track = 0) {
    return call<{ path: string; duration: number; ms: number }>("/music", { out_path: outPath, duration, cues, bpm, style, track }, signal);
  },
  stt(path: string, signal?: AbortSignal) {
    const s = loadSettings().speech.stt;
    return call<SttResult>("/stt", { path, provider: s.provider, model: s.model }, signal);
  },
};

// ---------- word error rate (for the "listen back" check) ----------
const ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"];
const TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"];
function numWords(n: number): string {
  if (n < 20) return ONES[n];
  if (n < 100) return TENS[Math.floor(n / 10)] + (n % 10 ? " " + ONES[n % 10] : "");
  if (n < 1000) return ONES[Math.floor(n / 100)] + " hundred" + (n % 100 ? " " + numWords(n % 100) : "");
  if (n < 1_000_000) return numWords(Math.floor(n / 1000)) + " thousand" + (n % 1000 ? " " + numWords(n % 1000) : "");
  return String(n);
}

export function normalizeForWer(s: string): string[] {
  return s
    .replace(/([a-z])([A-Z])/g, "$1 $2") // CamelCase names are read as two words
    .toLowerCase()
    .replace(/(\d),(\d)/g, "$1$2")
    .replace(/\d+/g, (m) => ` ${numWords(Number(m))} `)
    .replace(/[%]/g, " percent ")
    .replace(/[^a-z0-9' ]+/g, " ")
    .split(/\s+/)
    .filter(Boolean);
}

export function wer(reference: string, hypothesis: string): number {
  const r = normalizeForWer(reference);
  const h = normalizeForWer(hypothesis);
  if (r.length === 0) return h.length ? 1 : 0;
  const dp = Array.from({ length: r.length + 1 }, (_, i) => [i, ...Array(h.length).fill(0)]);
  for (let j = 1; j <= h.length; j++) dp[0][j] = j;
  for (let i = 1; i <= r.length; i++)
    for (let j = 1; j <= h.length; j++)
      dp[i][j] = Math.min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + (r[i - 1] === h[j - 1] ? 0 : 1));
  return dp[r.length][h.length] / r.length;
}
