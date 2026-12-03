import fs from "node:fs";
import path from "node:path";
import { ROOT } from "./paths.js";

/**
 * localreel.config.json: every model name and tuning value (role models, temperatures, context, speech engines,
 * render defaults). Code holds none of them. The packaged app points LOCALREEL_CONFIG at the copy it ships.
 */
export const CONFIG_FILE = path.resolve(process.env.LOCALREEL_CONFIG ?? path.join(ROOT, "localreel.config.json"));

function load(): { defaults: unknown; [k: string]: unknown } {
  if (!fs.existsSync(CONFIG_FILE)) throw new Error(`LocalReel config not found: ${CONFIG_FILE}`);
  return JSON.parse(fs.readFileSync(CONFIG_FILE, "utf8"));
}

export const CONFIG = load();
