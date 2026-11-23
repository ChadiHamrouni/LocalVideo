// Electron shell. Same Chromium as the HyperFrames renderer, so the preview matches the export.
// Dev: `npm run dev` starts backend + sidecar + Vite, then this window loads Vite.
// LOCALREEL_SPAWN=1 makes Electron start the backend and sidecar itself (closer to a packaged app).
const { app, BrowserWindow, shell } = require("electron");
const { spawn } = require("node:child_process");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..");
const UI_URL = process.env.LOCALREEL_UI_URL || "http://localhost:5173";
const children = [];

function startServices() {
  if (process.env.LOCALREEL_SPAWN !== "1") return;
  const opts = { cwd: ROOT, stdio: "inherit", shell: true, windowsHide: true };
  children.push(spawn("npx", ["tsx", "src/backend/server.ts"], opts));
  children.push(spawn("uv", ["run", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", "8765"], { ...opts, cwd: path.join(ROOT, "sidecar") }));
  children.push(spawn("uv", ["run", "uvicorn", "ai.server:app", "--host", "127.0.0.1", "--port", "8766"], { ...opts, cwd: path.join(ROOT, "sidecar") }));
}

function createWindow() {
  const win = new BrowserWindow({
    width: 1560,
    height: 960,
    backgroundColor: "#0b0b10",
    title: "LocalReel",
    autoHideMenuBar: true,
    webPreferences: { contextIsolation: true, sandbox: true },
  });
  win.loadURL(UI_URL);
  win.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: "deny" };
  });
}

app.whenReady().then(() => {
  startServices();
  createWindow();
  app.on("activate", () => BrowserWindow.getAllWindows().length === 0 && createWindow());
});
app.on("window-all-closed", () => {
  children.forEach((c) => c.kill());
  if (process.platform !== "darwin") app.quit();
});
