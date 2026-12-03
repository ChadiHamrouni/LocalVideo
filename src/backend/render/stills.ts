import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import type { Project } from "../model.js";
import { projectDir } from "../paths.js";
import { registryIncluder } from "../catalog/registry.js";
import { buildSceneDoc } from "./compose.js";
import { snapshot } from "./hyperframes.js";

/**
 * Stills of scenes as a viewer sees them, without rendering video: each scene's page is opened in the real
 * HyperFrames runtime and seeked to a few moments (~2-4 s per scene, two at a time). This is what the agent LOOKS
 * at while building and reviewing (sidecar media/look.py lays them out as a contact sheet for the vision model).
 * Cached by the scene's content and the theme, so an unchanged scene is never shot twice.
 */
const PARALLEL = 2;

export interface Still {
  id: string;
  index: number;
  t: number;
  path: string;
}

const key = (p: Project, i: number, fracs: number[]) =>
  crypto.createHash("sha1").update(JSON.stringify([p.scenes[i], p.theme, p.aspect, fracs, p.assets.map((a) => a.id)])).digest("hex").slice(0, 16);

export async function sceneStills(p: Project, ids: string[] = [], fracs: number[] = [0.65]): Promise<Still[]> {
  const want = new Set(ids);
  const idx = p.scenes.map((s, i) => i).filter((i) => !want.size || want.has(p.scenes[i].id));
  const root = path.join(projectDir(p.id), "look");
  const out: Still[] = [];
  let next = 0;
  async function one(i: number) {
    const s = p.scenes[i];
    const dir = path.join(root, key(p, i, fracs));
    const times = fracs.map((f) => Math.round(Math.min(s.duration - 0.05, Math.max(0.1, s.duration * f)) * 100) / 100);
    const done = times.map((_, k) => path.join(dir, `still-${k}.png`));
    if (!done.every((f) => fs.existsSync(f))) {
      fs.rmSync(dir, { recursive: true, force: true });
      fs.mkdirSync(dir, { recursive: true });
      const lib = registryIncluder();
      const html = buildSceneDoc(p, i, {
        fps: 30,
        transitionSec: 0,
        include: lib.include,
        assetUrl: (aid) => {
          const a = p.assets.find((x) => x.id === aid);
          if (!a) return null;
          const name = `asset-${a.id}${path.extname(a.file)}`;
          fs.copyFileSync(path.join(projectDir(p.id), a.file), path.join(dir, name));
          return name;
        },
      });
      fs.writeFileSync(path.join(dir, "index.html"), html);
      lib.copyTo(dir);
      try {
        const shots = await snapshot(dir, times, path.join(dir, "frames"));
        shots.forEach((f, k) => fs.copyFileSync(f, done[k]));
      } catch {
        return; // a scene that cannot be shot is left out (the review's render still checks it)
      }
    }
    times.forEach((t, k) => out.push({ id: s.id, index: i, t, path: done[k] }));
  }
  await Promise.all(
    Array.from({ length: Math.min(PARALLEL, idx.length) }, async () => {
      while (next < idx.length) await one(idx[next++]);
    }),
  );
  return out.sort((a, b) => a.index - b.index || a.t - b.t);
}
