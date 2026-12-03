import { spawnSync } from "node:child_process";
import fs from "node:fs";
import { FFMPEG } from "./hyperframes.js";

/**
 * Where a screen recording changes over time (the cursor, a click, typing, a new page), measured once per video on
 * 96x54 gray frames at 5 fps and cached next to the file. The app-demo camera follows it, so a zoom lands on the
 * action instead of on a point a model guessed from the recording's caption.
 */
const W = 96, H = 54, FPS = 5;
/** Gray levels: H.264 noise on a still screen stays well under this; a cursor or a typed letter is far above. */
const NOISE = 14;

/** One sample: its time in the recording (s), the box of changed cells (0-1, 5th-95th percentile) and their share. */
export type Activity = { t: number; x0: number; y0: number; x1: number; y1: number; share: number };
export type Shot = { at: number; x: number; y: number; zoom: number };

export function activity(file: string): Activity[] {
  const cache = `${file}.activity.json`;
  try {
    if (fs.statSync(cache).mtimeMs >= fs.statSync(file).mtimeMs) return JSON.parse(fs.readFileSync(cache, "utf8"));
  } catch {
    /* not measured yet */
  }
  const px = W * H;
  const raw = spawnSync(FFMPEG, ["-v", "error", "-i", file, "-vf", `fps=${FPS},scale=${W}:${H}:flags=area,format=gray`, "-f", "rawvideo", "pipe:1"], {
    maxBuffer: 1 << 28,
    windowsHide: true,
  }).stdout;
  const n = raw ? Math.floor(raw.length / px) : 0;
  const out: Activity[] = [];
  const q = (a: number[], p: number) => a[Math.min(a.length - 1, Math.floor(p * a.length))];
  for (let f = 1; f < n; f++) {
    const xs: number[] = [];
    const ys: number[] = [];
    for (let k = 0; k < px; k++) {
      if (Math.abs(raw[f * px + k] - raw[(f - 1) * px + k]) > NOISE) {
        xs.push(k % W);
        ys.push(Math.floor(k / W));
      }
    }
    if (!xs.length) {
      out.push({ t: f / FPS, x0: 0, y0: 0, x1: 0, y1: 0, share: 0 });
      continue;
    }
    xs.sort((a, b) => a - b);
    ys.sort((a, b) => a - b);
    const r = (v: number) => Math.round(v * 1000) / 1000;
    out.push({ t: f / FPS, x0: r(q(xs, 0.05) / W), x1: r((q(xs, 0.95) + 1) / W), y0: r(q(ys, 0.05) / H), y1: r((q(ys, 0.95) + 1) / H), share: r(xs.length / px) });
  }
  if (n) fs.writeFileSync(cache, JSON.stringify(out));
  return out;
}

/** Where the action is on average while a scene plays (0 = top, 1 = bottom), weighted by how much changes; null if
 * nothing does. A caption goes on the other side, so it never covers what the recording shows. */
export function actionY(acts: Activity[], mediaStart: number, speed: number, duration: number): number | null {
  const win = acts.filter((a) => a.share > 0 && a.share <= PAGE && a.t >= mediaStart && a.t < mediaStart + duration * speed);
  const w = win.reduce((s, a) => s + a.share, 0);
  return w ? win.reduce((s, a) => s + a.share * ((a.y0 + a.y1) / 2), 0) / w : null;
}

/** Camera moves take this long (app-demo eases each one); the window's own entrance takes the first ~1.2 s. */
const MOVE = 1.0, ENTER = 1.2, STEP = 2.0;
/** More than this share of the screen changing at once is a new page: pull back to show all of it. */
const PAGE = 0.3;
/** The changed area fills about this much of the frame after zooming, and the camera never goes closer than MAX_ZOOM. */
const FILL = 0.6, MAX_ZOOM = 2.2;

/**
 * The camera for a recording, in scene seconds: open on the whole screen, then every STEP seconds ease to where the
 * screen is changing during the next stretch, as close as that area allows; a new page pulls back out, quiet
 * stretches hold, and moves too small to read as intended are skipped.
 */
export function followCamera(acts: Activity[], mediaStart: number, speed: number, duration: number): Shot[] {
  const shots: Shot[] = [{ at: 0, x: 0.5, y: 0.5, zoom: 1 }];
  for (let at = ENTER; at + MOVE < duration - 0.4; at += STEP) {
    // What happens while the camera is there: from the end of this move to the start of the next.
    const m0 = mediaStart + (at + MOVE * 0.6) * speed;
    const m1 = mediaStart + (at + MOVE + STEP) * speed;
    const win = acts.filter((a) => a.t >= m0 && a.t < m1 && a.share > 0);
    if (!win.length) continue;
    let next: Shot;
    if (win.some((a) => a.share > PAGE)) next = { at, x: 0.5, y: 0.5, zoom: 1 };
    else {
      const x0 = Math.min(...win.map((a) => a.x0)), x1 = Math.max(...win.map((a) => a.x1));
      const y0 = Math.min(...win.map((a) => a.y0)), y1 = Math.max(...win.map((a) => a.y1));
      const zoom = Math.max(1, Math.min(MAX_ZOOM, FILL / Math.max(x1 - x0, 0.05), FILL / Math.max(y1 - y0, 0.05)));
      next = zoom < 1.1 ? { at, x: 0.5, y: 0.5, zoom: 1 } : { at, x: (x0 + x1) / 2, y: (y0 + y1) / 2, zoom: Math.round(zoom * 100) / 100 };
    }
    const prev = shots[shots.length - 1];
    if (Math.hypot(next.x - prev.x, next.y - prev.y) < 0.06 && Math.abs(next.zoom - prev.zoom) < 0.15) continue;
    shots.push(next);
  }
  return shots;
}
