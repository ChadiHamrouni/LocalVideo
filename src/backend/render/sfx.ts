import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import type { Project } from "../model.js";
import { projectDir } from "../paths.js";
import { FFMPEG } from "./hyperframes.js";
import { filmTimeline, transitionInSec, WHOOSH_SEC } from "./compose.js";

/**
 * Trailer sound design, generated with ffmpeg (no sample library, nothing to license) and placed from
 * the edit itself: whooshes on whips, glitches on glitch cuts, impacts on hard hits and a sub-bass drop under
 * the title. Plus each clip's own sound under the music. No risers: the rising rocket-like sweep into the title
 * and mid-film was the same generic sound in every film (removed at the user's request).
 */
export const SFX = {
  impact: { sec: 1.1, graph: "aevalsrc='0.9*sin(2*PI*(58*t-22*t*t))*exp(-5*t)+0.5*(random(0)*2-1)*exp(-28*t)':s=48000:d=1.1,lowpass=f=5000" },
  boom: { sec: 2.6, graph: "aevalsrc='0.95*sin(2*PI*(72*t-11*t*t))*exp(-1.3*t)+0.25*(random(0)*2-1)*exp(-14*t)':s=48000:d=2.6,lowpass=f=2500" },
  // Stuttering digital burst: gated noise plus a buzzy square tone, chopped every 40 ms.
  glitch: { sec: 0.32, graph: "aevalsrc='(0.55*(random(0)*2-1)+0.35*(2*gt(sin(2*PI*620*t),0)-1))*lt(mod(t,0.04),0.026)*(1-t/0.32)':s=48000:d=0.32,highpass=f=400" },
} as const;
export type SfxName = keyof typeof SFX | "whoosh";

/** Generate the kit once per project (files are tiny). */
export function ensureSfx(p: Project): Record<SfxName, string> {
  const out = {} as Record<SfxName, string>;
  for (const [name, def] of Object.entries(SFX)) {
    const rel = `audio/sfx-${name}.wav`;
    const abs = path.join(projectDir(p.id), rel);
    if (!fs.existsSync(abs)) {
      fs.mkdirSync(path.dirname(abs), { recursive: true });
      spawnSync(FFMPEG, ["-y", "-v", "error", "-f", "lavfi", "-i", `${def.graph},aformat=channel_layouts=stereo`, abs], { windowsHide: true });
    }
    out[name as SfxName] = rel;
  }
  out.whoosh = "audio/whoosh.wav";
  return out;
}

export interface AudioCue {
  /** Project-relative file. */
  file: string;
  /** Film time the sound starts. */
  at: number;
  gain: number;
  /** Seek into the file / length to use (clip audio). */
  ss?: number;
  t?: number;
  /** Playback speed (clip audio in slow motion / sped-up shots). */
  rate?: number;
  /** For the live preview element. */
  dur: number;
}

const WHOOSH_T = new Set(["whip-left", "whip-right", "whip-up", "swoosh", "zoom", "flash", "cover"]);

/** Sound-design cues for a film-style project (empty for plain projects). */
export function sfxCues(p: Project, T: number): AudioCue[] {
  if (p.audioStyle !== "film" || !p.scenes.length) return [];
  const kit = ensureSfx(p);
  const tl = filmTimeline(p, T);
  const out: AudioCue[] = [];
  const last = p.scenes.length - 1;
  let lastImpact = -9;
  p.scenes.forEach((s, i) => {
    const start = tl[i].start;
    const ti = transitionInSec(p, i, T);
    const props = s.props as any;
    if (i > 0 && WHOOSH_T.has(s.transition)) out.push({ file: kit.whoosh, at: Math.max(0, start + ti / 2 - WHOOSH_SEC / 2), gain: 0.75, dur: WHOOSH_SEC });
    if ((i > 0 && (s.transition === "glitch" || s.transition === "pixel")) || (s.block === "type" && props.style === "glitch"))
      out.push({ file: kit.glitch, at: Math.max(0, start - 0.04), gain: 0.55, dur: SFX.glitch.sec });
    const hit = i === 0 || (s.block === "type" && ["slam", "stack", "mask"].includes(props.style)) || (s.transition === "cut" && s.duration >= 1.8);
    if (i !== last && hit && start - lastImpact >= 2.4) {
      out.push({ file: kit.impact, at: Math.max(0, start), gain: 0.85, dur: SFX.impact.sec });
      lastImpact = start;
    }
  });
  // The reveal: a sub-bass drop under the final title.
  out.push({ file: kit.boom, at: tl[last].start, gain: 1.0, dur: SFX.boom.sec });
  return out;
}
