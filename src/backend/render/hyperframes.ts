import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import path from "node:path";
import fs from "node:fs";
import { ROOT } from "../paths.js";
import { loadSettings } from "../settings.js";

const require = createRequire(import.meta.url);

export const FFMPEG: string = (require("ffmpeg-static") as string) ?? "ffmpeg";
export const FFPROBE: string = (require("@ffprobe-installer/ffprobe") as { path: string }).path;
const HF_BIN = path.join(ROOT, "node_modules", "hyperframes", "bin", "hyperframes.mjs");

const COMMON_CHROME = [
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome",
];

/** The Chrome renders use: the one set in Settings, else an installed Chrome (undefined: HyperFrames downloads its own). */
export function browserPath(): string | undefined {
  return loadSettings().render.browserPath || COMMON_CHROME.find((p) => fs.existsSync(p));
}

function hfEnv(): NodeJS.ProcessEnv {
  const browser = browserPath();
  return {
    ...process.env,
    HYPERFRAMES_NO_TELEMETRY: "1",
    DO_NOT_TRACK: "1",
    HYPERFRAMES_FFMPEG_PATH: FFMPEG,
    HYPERFRAMES_FFPROBE_PATH: FFPROBE,
    ...(browser ? { HYPERFRAMES_BROWSER_PATH: browser } : {}),
    // A render lock would serialize our parallel per-scene renders; we schedule ourselves.
    HYPERFRAMES_RENDER_LOCK: "off",
    NO_COLOR: "1",
  };
}

export interface RunResult {
  code: number;
  stdout: string;
  stderr: string;
}

export function run(cmd: string, args: string[], opts: { cwd?: string; env?: NodeJS.ProcessEnv; onLine?: (l: string) => void; signal?: AbortSignal } = {}) {
  return new Promise<RunResult>((resolve, reject) => {
    const child = spawn(cmd, args, { cwd: opts.cwd, env: opts.env ?? process.env, windowsHide: true });
    let stdout = "";
    let stderr = "";
    const onData = (buf: Buffer, which: "out" | "err") => {
      const s = buf.toString();
      if (which === "out") stdout += s;
      else stderr += s;
      if (opts.onLine) s.split(/\r?\n/).filter(Boolean).forEach(opts.onLine);
    };
    child.stdout.on("data", (b) => onData(b, "out"));
    child.stderr.on("data", (b) => onData(b, "err"));
    child.on("error", reject);
    child.on("close", (code) => resolve({ code: code ?? 1, stdout, stderr }));
    opts.signal?.addEventListener("abort", () => killTree(child.pid, () => child.kill()));
  });
}

/**
 * Stop a process AND everything it started. On Windows `child.kill()` ends only the process itself: a cancelled
 * HyperFrames render or snapshot left its headless Chromes running (13 of them, ~2 GB, after a few cancels).
 */
export function killTree(pid: number | undefined, fallback: () => void) {
  if (!pid) return fallback();
  if (process.platform === "win32") {
    const k = spawn("taskkill", ["/pid", String(pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" });
    k.on("error", fallback);
  } else {
    try {
      process.kill(-pid, "SIGKILL"); // a detached child leads its own group
    } catch {
      fallback();
    }
  }
}

/**
 * One HyperFrames process at a time: each one drives its own headless Chromes, and a film's background pre-render,
 * the agent's stills and its frame checks running together took a 16 GB laptop out of memory (VS Code froze, ffmpeg
 * could not allocate). Work waits its turn instead; a cancelled waiter leaves the queue.
 */
let hfQueue: Promise<unknown> = Promise.resolve();
export function hyperframes(args: string[], opts: { cwd?: string; onLine?: (l: string) => void; signal?: AbortSignal } = {}) {
  const mine = hfQueue.then(() => {
    if (opts.signal?.aborted) return { code: 1, stdout: "", stderr: "cancelled" } as RunResult;
    return run(process.execPath, [HF_BIN, ...args], { ...opts, env: hfEnv() });
  });
  hfQueue = mine.catch(() => undefined);
  return mine;
}

/** Run other headless-Chrome work (the text layout check) in the same one-at-a-time queue as HyperFrames. */
export function exclusive<T>(fn: () => Promise<T>): Promise<T> {
  const mine = hfQueue.then(fn);
  hfQueue = mine.catch(() => undefined);
  return mine;
}

export async function renderComposition(
  dir: string,
  out: string,
  opts: { quality: string; fps: number; workers: "auto" | number; gpu: boolean; onLine?: (l: string) => void; signal?: AbortSignal },
) {
  // Frames extracted from footage go to a per-render work dir that is cleaned afterwards, instead of a
  // permanent cache that grows by gigabytes with every new screen recording.
  const args = ["render", dir, "-o", out, "-q", opts.quality, "-f", String(opts.fps), "-w", String(opts.workers), "--quiet", "--frames-cache-dir", "off"];
  if (opts.gpu) args.push("--gpu");
  const r = await hyperframes(args, { onLine: opts.onLine, signal: opts.signal });
  if (r.code !== 0 || !fs.existsSync(out)) {
    throw new Error(`hyperframes render failed (${r.code}): ${(r.stderr || r.stdout).slice(-1500)}`);
  }
}

/** Grab PNG stills at exact times. Returns file paths in order. */
export async function snapshot(dir: string, times: number[], outDir: string): Promise<string[]> {
  fs.rmSync(outDir, { recursive: true, force: true });
  const r = await hyperframes(["snapshot", dir, "--at", times.map((t) => t.toFixed(2)).join(","), "--no-end", "-o", outDir, "--json"]);
  const json = extractJson(r.stdout);
  if (!json?.ok) throw new Error(`snapshot failed: ${(r.stderr || r.stdout).slice(-800)}`);
  return (json.frames as Array<{ path: string }>).map((f) => f.path);
}

/** Deterministic critic: lint + runtime + layout overflow + WCAG contrast, as JSON. */
export async function check(dir: string): Promise<any> {
  const r = await hyperframes(["check", dir, "--json", "--no-cache", "--samples", "6", "--budget", "120s"]);
  return extractJson(r.stdout) ?? { ok: false, raw: (r.stdout + r.stderr).slice(-2000) };
}

/**
 * Downscale an image for a vision model and return base64 JPEG.
 * A 1920x1080 frame costs thousands of image tokens; ~1000px wide is plenty for QA and captions.
 */
export async function imageForVision(file: string, maxWidth = 1024): Promise<string> {
  const out = `${file}.vlm.jpg`;
  const r = await run(FFMPEG, ["-y", "-v", "error", "-i", file, "-vf", `scale='min(${maxWidth},iw)':-2`, "-q:v", "4", "-frames:v", "1", out]);
  if (r.code !== 0 || !fs.existsSync(out)) return fs.readFileSync(file).toString("base64");
  const b64 = fs.readFileSync(out).toString("base64");
  fs.rmSync(out, { force: true });
  return b64;
}

function extractJson(s: string): any {
  const start = s.indexOf("{");
  if (start < 0) return null;
  for (let end = s.lastIndexOf("}"); end > start; end = s.lastIndexOf("}", end - 1)) {
    try {
      return JSON.parse(s.slice(start, end + 1));
    } catch {
      /* keep shrinking */
    }
  }
  return null;
}
