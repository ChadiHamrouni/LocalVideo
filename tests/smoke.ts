/**
 * End-to-end smoke test against a running backend + sidecar + Ollama:
 *   create project -> storyboard (LLM) -> voice (TTS + listen-back STT) -> review (check + VLM) -> draft render
 * Usage: npm run smoke [-- --skip-review] [-- --skip-render]
 */
export {};
const BASE = process.env.LOCALREEL_URL ?? "http://127.0.0.1:8790";
const args = new Set(process.argv.slice(2));

async function api(method: string, path: string, body?: unknown) {
  const r = await fetch(BASE + path, {
    method,
    headers: body ? { "content-type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const j: any = await r.json();
  if (!r.ok) throw new Error(`${method} ${path}: ${j.error ?? r.status}`);
  return j;
}

async function waitIdle(id: string, label: string) {
  const t0 = Date.now();
  for (;;) {
    await new Promise((r) => setTimeout(r, 1500));
    const { job, project } = await api("GET", `/api/projects/${id}`);
    if (!job) {
      console.log(`  ${label} finished in ${((Date.now() - t0) / 1000).toFixed(1)}s`);
      return project;
    }
  }
}

const health = await api("GET", "/api/health");
console.log("health:", JSON.stringify({ ollama: health.ollama.ok, sidecar: health.sidecar.ok }));

const p = await api("POST", "/api/projects", {
  aspect: "16:9",
  brief: {
    product: "LocalReel",
    description: "A desktop app that turns any project into a polished launch video using small local AI models. No cloud, no subscription.",
    features: ["Writes the storyboard and voice-over with a local LLM", "Renders crisp motion graphics from HTML", "Listens back to its own narration and fixes mistakes", "Runs on an 8 GB laptop GPU"],
    audience: "indie developers",
    tone: "confident, warm, concise",
    cta: "Download it free on GitHub",
    url: "github.com/localreel",
    durationSec: 30,
  },
});
console.log("project:", p.id);

await api("POST", `/api/projects/${p.id}/storyboard`);
let proj = await waitIdle(p.id, "storyboard + voice");
for (const s of proj.scenes) {
  console.log(`  [${s.purpose}] ${s.block} ${s.duration}s | ${JSON.stringify(s.props).slice(0, 110)}`);
  console.log(`     VO: ${s.narration}${s.audio ? ` (${s.audio.duration.toFixed(1)}s, WER ${s.audio.wer !== undefined ? (s.audio.wer * 100).toFixed(0) + "%" : "-"})` : " (no audio)"}`);
}

if (!args.has("--skip-review")) {
  await api("POST", `/api/projects/${p.id}/review`, { vision: true });
  proj = await waitIdle(p.id, "review");
  for (const s of proj.scenes) for (const i of s.issues) console.log(`  issue ${s.id} [${i.source}/${i.severity}] ${i.message.slice(0, 140)}`);
}

if (!args.has("--skip-render")) {
  await api("POST", `/api/projects/${p.id}/render`, { quality: "draft" });
  proj = await waitIdle(p.id, "draft render");
  console.log("  output:", proj.lastRender ? `${BASE}/files/projects/${p.id}/${proj.lastRender.file}` : "(none — check backend log)");
  // Second render with no changes should be served entirely from the scene cache.
  await api("POST", `/api/projects/${p.id}/render`, { quality: "draft" });
  proj = await waitIdle(p.id, "cached re-render");
}
console.log("done:", p.id);
