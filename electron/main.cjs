// Electron shell. Same Chromium as the HyperFrames renderer, so the preview matches the export.
//
// Dev (`npm run dev`): the dev stack runs backend + Python services + Vite; this window loads Vite.
//   LOCALREEL_SPAWN=1 makes Electron start the dev services itself.
// Packaged (installed app): everything runs inside the app, never in a browser.
//   - First launch: a setup window installs Python and the AI packages once (bundled uv, locked versions) into the
//     user's data folder, showing progress. Later launches skip it.
//   - Every launch: starts its own Node backend (Electron's Node, the bundled backend) and both Python services on
//     the app's own ports (never the dev ports), waits until they answer, then shows the UI in this window, served
//     by the backend. Closing the window stops every process it started, including their children.
const { app, BrowserWindow, shell, dialog } = require("electron");
const { spawn, spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");

const ROOT = path.resolve(__dirname, "..");
// Rendered from src/ui/public/logo.svg by scripts/prepare-pack.mjs (the window and taskbar show it in dev too, once built).
const ICON = path.join(ROOT, "build", "icon.png");
const children = [];

// ---------------------------------------------------------------- dev
const DEV_UI_URL = process.env.LOCALREEL_UI_URL || "http://localhost:5173";

function startDevServices() {
  if (process.env.LOCALREEL_SPAWN !== "1") return;
  const opts = { cwd: ROOT, stdio: "inherit", shell: true, windowsHide: true };
  children.push(spawn("npx", ["tsx", "src/backend/server.ts"], opts));
  children.push(spawn("uv", ["run", "uvicorn", "app:speech_app", "--factory", "--host", "127.0.0.1", "--port", "8765"], { ...opts, cwd: path.join(ROOT, "sidecar") }));
  children.push(spawn("uv", ["run", "uvicorn", "app:ai_app", "--factory", "--host", "127.0.0.1", "--port", "8766"], { ...opts, cwd: path.join(ROOT, "sidecar") }));
}

// ---------------------------------------------------------------- packaged
// The app's own ports, away from the dev stack's 8790/8766/8765 so both can run on one machine.
const PORTS = { backend: 47790, ai: 47766, speech: 47765 };
// Bump when sidecar/pyproject.toml or uv.lock change: the next launch re-syncs the Python environment.
const PYTHON_ENV_VERSION = "1";

const res = () => process.resourcesPath; // installed app: <install>/resources
const user = () => app.getPath("userData"); // %APPDATA%/LocalReel
const P = {
  data: () => path.join(user(), "data"),
  env: () => path.join(user(), "python-env"),
  pythons: () => path.join(user(), "python"),
  uvCache: () => path.join(user(), "uv-cache"),
  models: () => path.join(user(), "models"),
  config: () => path.join(res(), "localreel.config.json"), // models and tuning (edit it, then restart the app)
  logs: () => path.join(user(), "logs"),
  marker: () => path.join(user(), "python-env", ".localreel-env"),
  // LOCALREEL_PYTHON: use an existing Python environment instead (tests, or machines that manage their own).
  python: () => process.env.LOCALREEL_PYTHON || path.join(user(), "python-env", "Scripts", "python.exe"),
  sidecar: () => path.join(res(), "sidecar"),
  uv: () => path.join(res(), "bin", "uv.exe"),
  backend: () => path.join(ROOT, "build", "backend", "server.mjs"),
  seed: () => path.join(res(), "seed-cache"),
  ui: () => path.join(ROOT, "dist", "ui"),
};

/** A plain status window (setup progress, starting, errors): no browser, no dev server. */
function statusWindow() {
  const win = new BrowserWindow({ width: 720, height: 460, resizable: false, backgroundColor: "#0b0b10", title: "LocalReel", autoHideMenuBar: true, show: false,
    webPreferences: { contextIsolation: true, sandbox: true } });
  const html = `<!doctype html><html><head><meta charset="utf-8"><style>
    body{margin:0;font:14px/1.5 "Segoe UI",system-ui,sans-serif;background:#0b0b10;color:#e8eef2;display:flex;flex-direction:column;height:100vh}
    header{padding:28px 32px 8px}h1{margin:0;font-size:22px}p{margin:6px 0 0;color:#9fb0bb}
    .bar{margin:18px 32px 0;height:6px;border-radius:3px;background:#1b2530;overflow:hidden}.fill{height:100%;width:3%;background:#22d3ee;transition:width .4s}
    pre{flex:1;margin:16px 32px 28px;padding:12px;background:#070a0e;border:1px solid #1b2530;border-radius:8px;overflow:auto;font:12px/1.45 Consolas,monospace;color:#8aa2b2;white-space:pre-wrap}
  </style></head><body><header><h1 id="t">Starting LocalReel</h1><p id="s">One moment…</p></header>
  <div class="bar"><div class="fill" id="f"></div></div><pre id="l"></pre></body></html>`;
  win.loadURL("data:text/html;charset=utf-8," + encodeURIComponent(html));
  win.once("ready-to-show", () => win.show());
  const js = (code) => win.webContents.executeJavaScript(code).catch(() => {});
  return {
    win,
    title: (t, s) => js(`document.getElementById("t").textContent=${JSON.stringify(t)};document.getElementById("s").textContent=${JSON.stringify(s)}`),
    progress: (k) => js(`document.getElementById("f").style.width="${Math.round(Math.max(0.03, Math.min(1, k)) * 100)}%"`),
    line: (l) => js(`(()=>{const e=document.getElementById("l");e.textContent+=${JSON.stringify(l + "\n")};e.scrollTop=e.scrollHeight})()`),
  };
}

function logStream(name) {
  fs.mkdirSync(P.logs(), { recursive: true });
  return fs.createWriteStream(path.join(P.logs(), `${name}.log`), { flags: "w" });
}

/** First launch (or after the Python dependencies change): install Python + the AI packages with the bundled uv. */
async function ensurePython(ui) {
  if (process.env.LOCALREEL_PYTHON) return;
  if (fs.existsSync(P.python()) && fs.existsSync(P.marker()) && fs.readFileSync(P.marker(), "utf8").trim() === PYTHON_ENV_VERSION) return;
  ui.title("Setting up LocalReel", "Downloading Python and the AI packages (about 3 GB, only this once). This takes a few minutes.");
  const log = logStream("setup");
  const env = {
    ...process.env,
    UV_PROJECT_ENVIRONMENT: P.env(), // the environment lives in the user's folder, never next to the installed code
    UV_PYTHON_INSTALL_DIR: P.pythons(),
    UV_CACHE_DIR: P.uvCache(),
    UV_PYTHON_PREFERENCE: "only-managed", // a Python of our own, not whatever the machine has
    UV_NO_PROGRESS: "1",
  };
  const args = ["sync", "--frozen", "--no-dev", "--python", "3.12", "--project", P.sidecar()];
  let seen = 0;
  await new Promise((resolve, reject) => {
    const p = spawn(P.uv(), args, { env, windowsHide: true });
    const onData = (b) => {
      const text = b.toString();
      log.write(text);
      for (const l of text.split(/\r?\n/).filter(Boolean)) {
        ui.line(l.slice(0, 160));
        // uv prints one line per package it downloads/installs: a coarse but honest progress signal.
        if (/Downloading|Downloaded|Installed|Prepared|Resolved|Built/.test(l)) ui.progress(Math.min(0.95, (++seen) / 140));
      }
    };
    p.stdout.on("data", onData);
    p.stderr.on("data", onData);
    p.on("error", reject);
    p.on("close", (code) => (code === 0 ? resolve() : reject(new Error(`Setup failed (uv exited with ${code}). See ${path.join(P.logs(), "setup.log")}.`))));
  });
  fs.writeFileSync(P.marker(), PYTHON_ENV_VERSION);
  ui.progress(1);
}

/** The animation library and the caches built from it (tags, looks, embeddings) ship with the app: copied into the
 * user's data folder on first launch, never over files already there (the user's own caches win). */
function seedCaches() {
  const from = P.seed();
  if (!fs.existsSync(from)) return;
  const to = path.join(P.data(), "cache");
  fs.mkdirSync(to, { recursive: true });
  for (const name of fs.readdirSync(from)) {
    const dest = path.join(to, name);
    if (!fs.existsSync(dest)) fs.cpSync(path.join(from, name), dest, { recursive: true });
  }
}

function startPackagedServices() {
  const urls = { ai: `http://127.0.0.1:${PORTS.ai}`, speech: `http://127.0.0.1:${PORTS.speech}`, backend: `http://127.0.0.1:${PORTS.backend}` };
  fs.mkdirSync(P.data(), { recursive: true });
  const common = { windowsHide: true };
  const pipe = (child, name) => {
    const log = logStream(name);
    child.stdout?.pipe(log);
    child.stderr?.pipe(log);
    children.push(child);
  };
  // Node backend: Electron's own Node runs the bundled backend (no Node install needed). Its HyperFrames children
  // inherit ELECTRON_RUN_AS_NODE, so they run as Node too.
  pipe(spawn(process.execPath, [P.backend()], { ...common, cwd: ROOT, env: {
    ...process.env, ELECTRON_RUN_AS_NODE: "1", LOCALREEL_ROOT: ROOT, LOCALREEL_DATA: P.data(), LOCALREEL_PORT: String(PORTS.backend),
    LOCALREEL_UI_DIR: P.ui(), LOCALREEL_AI_URL: urls.ai, LOCALREEL_SIDECAR_URL: urls.speech, LOCALREEL_LOGS: P.logs(), LOCALREEL_CONFIG: P.config(),
  } }), "backend");
  const pyEnv = { ...process.env, LOCALREEL_BACKEND: urls.backend, LOCALREEL_MODELS: P.models(), LOCALREEL_CONFIG: P.config(), PYTHONIOENCODING: "utf-8", HF_HUB_DISABLE_SYMLINKS_WARNING: "1" };
  pipe(spawn(P.python(), ["-m", "uvicorn", "app:speech_app", "--factory", "--host", "127.0.0.1", "--port", String(PORTS.speech)], { ...common, cwd: P.sidecar(), env: pyEnv }), "speech");
  pipe(spawn(P.python(), ["-m", "uvicorn", "app:ai_app", "--factory", "--host", "127.0.0.1", "--port", String(PORTS.ai)], { ...common, cwd: P.sidecar(), env: pyEnv }), "ai");
  return urls;
}

function waitFor(url, ms) {
  const t0 = Date.now();
  return new Promise((resolve, reject) => {
    const tryOnce = () => {
      const req = http.get(url, (r) => (r.resume(), r.statusCode && r.statusCode < 500 ? resolve() : retry()));
      req.on("error", retry);
      req.setTimeout(3000, () => req.destroy());
    };
    const retry = () => (Date.now() - t0 > ms ? reject(new Error(`${url} did not start`)) : setTimeout(tryOnce, 500));
    tryOnce();
  });
}

async function startPackaged() {
  const ui = statusWindow();
  try {
    await ensurePython(ui);
    ui.title("Starting LocalReel", "Starting the editor and the local AI services…");
    ui.progress(0.3);
    seedCaches();
    const urls = startPackagedServices();
    await waitFor(`${urls.backend}/api/settings`, 120_000);
    ui.progress(1);
    const win = mainWindow(urls.backend + "/");
    win.once("ready-to-show", () => ui.win.close());
  } catch (e) {
    ui.title("LocalReel could not start", String(e.message || e));
    dialog.showErrorBox("LocalReel could not start", `${e.message || e}\n\nLogs: ${P.logs()}`);
  }
}

// ---------------------------------------------------------------- window + lifecycle
function mainWindow(url) {
  const win = new BrowserWindow({
    width: 1560,
    height: 960,
    backgroundColor: "#0b0b10",
    title: "LocalReel",
    autoHideMenuBar: true,
    show: false,
    ...(fs.existsSync(ICON) ? { icon: ICON } : {}),
    webPreferences: { contextIsolation: true, sandbox: true },
  });
  win.loadURL(url);
  win.once("ready-to-show", () => win.show());
  // Links leave the app for the user's browser; the app itself never opens in one.
  win.webContents.setWindowOpenHandler(({ url: u }) => {
    shell.openExternal(u);
    return { action: "deny" };
  });
  return win;
}

/** Stop a child AND everything it started (on Windows, kill() alone leaves e.g. HyperFrames' Chromes running). */
function stopTree(child) {
  if (!child.pid || child.exitCode !== null) return;
  if (process.platform === "win32") spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], { windowsHide: true });
  else child.kill("SIGKILL");
}

if (!app.requestSingleInstanceLock()) app.quit(); // one LocalReel at a time: a second launch focuses the first
else {
  app.on("second-instance", () => {
    const w = BrowserWindow.getAllWindows()[0];
    if (w) (w.isMinimized() && w.restore(), w.focus());
  });
  app.whenReady().then(() => {
    if (app.isPackaged) startPackaged();
    else {
      startDevServices();
      mainWindow(DEV_UI_URL);
    }
  });
  app.on("window-all-closed", () => {
    children.forEach(stopTree);
    app.quit();
  });
  app.on("before-quit", () => children.forEach(stopTree));
}
