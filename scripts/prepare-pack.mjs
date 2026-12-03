// Prepares everything the Windows installer carries besides the Electron app itself:
//   build/backend/server.mjs  the Node backend, bundled (npm packages stay in node_modules)
//   dist/ui                   the UI, built by Vite
//   build/icon.png            the app icon, rendered from src/ui/public/logo.svg
//   build/bin/uv.exe          uv, which installs Python + the AI packages on first launch (from sidecar/uv.lock)
//   build/seed-cache          the animation library and the caches built from it (copied into the user's data
//                             folder on first launch, never over existing files)
//   node scripts/prepare-pack.mjs [dataDir]     (dataDir: where the source caches are; default $LOCALREEL_DATA, else data-demo)
import fs from "node:fs";
import path from "node:path";
import { execFileSync, execSync } from "node:child_process";

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1")), "..");
const DATA = path.resolve(process.argv[2] ?? process.env.LOCALREEL_DATA ?? path.join(ROOT, "data-demo"));
const step = (m) => console.log(`\n== ${m}`);
const run = (cmd) => execSync(cmd, { cwd: ROOT, stdio: "inherit" });

step("backend bundle");
run(`npx esbuild src/backend/server.ts --bundle --platform=node --format=esm --target=node20 --packages=external --outfile=build/backend/server.mjs --log-level=warning`);

step("UI build");
run("npx vite build --logLevel warn");

step("app icon");
{
  const { default: sharp } = await import("sharp");
  fs.mkdirSync(path.join(ROOT, "build"), { recursive: true });
  await sharp(path.join(ROOT, "src", "ui", "public", "logo.svg"), { density: 400 }).resize(512, 512).png().toFile(path.join(ROOT, "build", "icon.png"));
  console.log("rendered build/icon.png from src/ui/public/logo.svg");
}

step("uv.exe");
const uv = process.platform === "win32"
  ? execFileSync("where", ["uv"], { encoding: "utf8" }).split(/\r?\n/).find((l) => l.toLowerCase().endsWith("uv.exe"))
  : execFileSync("which", ["uv"], { encoding: "utf8" }).trim();
if (!uv || !fs.existsSync(uv)) throw new Error("uv not found on PATH: install it (https://docs.astral.sh/uv/) to build the installer");
fs.mkdirSync(path.join(ROOT, "build", "bin"), { recursive: true });
fs.copyFileSync(uv, path.join(ROOT, "build", "bin", path.basename(uv)));
console.log(`copied ${uv}`);

step("seed caches");
const seed = path.join(ROOT, "build", "seed-cache");
fs.rmSync(seed, { recursive: true, force: true });
fs.mkdirSync(seed, { recursive: true });
const cache = path.join(DATA, "cache");
for (const name of ["hf-registry", "item-tags.json", "item-looks.json", "template-embeddings.json", "ai-embeddings.json", "ai-icon-embeddings.json", "ai-icon-words.json"]) {
  const from = path.join(cache, name);
  if (!fs.existsSync(from)) {
    console.log(`missing (skipped): ${from}`);
    continue;
  }
  fs.cpSync(from, path.join(seed, name), { recursive: true, filter: (src) => !src.includes(`${path.sep}embeddings.json`) || name !== "hf-registry" });
  console.log(`seeded ${name}`);
}
console.log("\nready: run `npx electron-builder --win` (or `npm run dist`)");
