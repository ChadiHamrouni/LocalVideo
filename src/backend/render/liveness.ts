import { spawnSync } from "node:child_process";
import type { Issue, Project } from "../model.js";
import { filmTimeline, VO_OFFSET } from "./compose.js";
import { FFMPEG } from "./hyperframes.js";

/** Mean frame-to-frame change (0-255, 64x36 gray at 10 fps) below which the picture reads as still. */
const STILL = 0.8;
const FPS = 10;
/** Longest still picture a viewer tolerates while someone talks over it, and with nothing heard at all. */
const MAX_FROZEN = 3.0;
const MAX_DEAD = 1.2;

export interface LivenessFinding {
  sceneId: string;
  kind: "frozen" | "dead-air";
  from: number;
  to: number;
}

/**
 * What the viewer experiences over time in a rendered film: is something moving, is someone speaking?
 * Finds frozen pictures (nothing animates for a while) and dead air (nothing animates and nobody speaks)
 * inside each scene, skipping the transitions at both ends.
 */
export function liveness(p: Project, mp4: string, transitionSec: number): LivenessFinding[] {
  const W = 64, H = 36, px = W * H;
  const raw = spawnSync(FFMPEG, ["-v", "error", "-i", mp4, "-vf", `fps=${FPS},scale=${W}:${H},format=gray`, "-f", "rawvideo", "pipe:1"], {
    maxBuffer: 1 << 30,
    windowsHide: true,
  }).stdout;
  const frames = raw ? Math.floor(raw.length / px) : 0;
  if (frames < 2) return [];
  const still: boolean[] = [true];
  for (let f = 1; f < frames; f++) {
    let d = 0;
    for (let k = 0; k < px; k++) d += Math.abs(raw[f * px + k] - raw[(f - 1) * px + k]);
    still.push(d / px < STILL);
  }
  const tl = filmTimeline(p, transitionSec);
  const words = p.scenes.flatMap((s, i) => (s.audio?.words ?? []).map((w) => [tl[i].start + VO_OFFSET + w.start, tl[i].start + VO_OFFSET + w.end]));
  const speaking = (t: number) => words.some(([a, b]) => t >= a - 0.25 && t <= b + 0.25);

  const out: LivenessFinding[] = [];
  tl.forEach((x, i) => {
    const a = Math.ceil((x.start + transitionSec) * FPS);
    const b = Math.min(frames, Math.floor((x.end - transitionSec) * FPS));
    for (const kind of ["frozen", "dead-air"] as const) {
      const limit = kind === "frozen" ? MAX_FROZEN : MAX_DEAD;
      let run = -1;
      for (let f = a; f <= b; f++) {
        const hit = f < b && still[f] && (kind === "frozen" || !speaking(f / FPS));
        if (hit && run < 0) run = f;
        if (!hit && run >= 0) {
          if ((f - run) / FPS >= limit) out.push({ sceneId: x.id, kind, from: run / FPS, to: f / FPS });
          run = -1;
        }
      }
    }
  });
  return out;
}

/** Liveness findings as scene issues (they replace the previous ones; other issues are kept). */
export function livenessIssues(p: Project, findings: LivenessFinding[]): Project {
  const TAG = "Timing:";
  for (const s of p.scenes) {
    const mine: Issue[] = findings
      .filter((f) => f.sceneId === s.id)
      .map((f) => ({
        source: "check",
        severity: f.kind === "dead-air" ? "error" : "warning",
        message:
          f.kind === "dead-air"
            ? `${TAG} nothing moves and nobody speaks for ${(f.to - f.from).toFixed(1)} s (${f.from.toFixed(1)}-${f.to.toFixed(1)} s).`
            : `${TAG} the picture stays still for ${(f.to - f.from).toFixed(1)} s (${f.from.toFixed(1)}-${f.to.toFixed(1)} s); a shorter line or a second visual would keep it moving.`,
      }));
    s.issues = [...s.issues.filter((i) => !i.message.startsWith(TAG)), ...mine];
  }
  return p;
}
