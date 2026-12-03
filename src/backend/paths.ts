import path from "node:path";
import fs from "node:fs";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));

/** The app's own files: the repository in dev (two levels up from src/backend); the install folder when packaged
 * (the bundled backend sits elsewhere, so the app passes LOCALREEL_ROOT). */
export const ROOT = path.resolve(process.env.LOCALREEL_ROOT ?? path.join(here, "..", ".."));
/** The built UI, served by the backend itself in the packaged app (no dev server, no browser). */
export const UI_DIR = process.env.LOCALREEL_UI_DIR ?? "";

/** All user data lives here: settings, projects, render cache. Override with LOCALREEL_DATA. */
export const DATA_DIR = path.resolve(process.env.LOCALREEL_DATA ?? path.join(ROOT, "data"));
export const PROJECTS_DIR = path.join(DATA_DIR, "projects");
export const CACHE_DIR = path.join(DATA_DIR, "cache");
export const SETTINGS_FILE = path.join(DATA_DIR, "settings.json");

/** HyperFrames runtime, served locally so previews work offline. */
export const HF_RUNTIME_FILE = path.join(
  ROOT,
  "node_modules",
  "@hyperframes",
  "core",
  "dist",
  "hyperframe.runtime.iife.js",
);

for (const d of [DATA_DIR, PROJECTS_DIR, CACHE_DIR]) fs.mkdirSync(d, { recursive: true });

export const projectDir = (id: string) => path.join(PROJECTS_DIR, id);
