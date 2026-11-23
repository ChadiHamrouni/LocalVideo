import { useEffect, useMemo, useRef, useState } from "react";
import { api, type AppEvent } from "../api";
import { Button } from "./ui";
import { Icon } from "./icons";

const LABEL: Record<string, string> = {
  render: "Exporting video",
  storyboard: "Writing storyboard",
  voice: "Recording voice-over",
  review: "Reviewing frames",
  chat: "Assistant working",
  describe: "Describing media",
  edit: "Updating scene",
  regenerate: "Rewriting scene",
  autofix: "Fixing scene",
};

/**
 * Floating progress for long tasks (exports especially). Visible on every page, never blocks the UI:
 * you can keep editing, browse projects or change settings while a video renders.
 */
export function JobDock({ jobs, events, open }: { jobs: Array<{ projectId: string; name: string; startedAt: number }>; events: AppEvent[]; open: (id: string) => void }) {
  const [names, setNames] = useState<Record<string, string>>({});
  const [finished, setFinished] = useState<Array<{ projectId: string; ok: boolean; file?: string; at: number }>>([]);
  const prev = useRef<typeof jobs>([]);
  const [, tick] = useState(0);

  // When an export disappears from the running list, turn its card into a result: ready + Download, or stopped.
  useEffect(() => {
    const gone = prev.current.filter((p) => p.name === "render" && !jobs.some((j) => j.projectId === p.projectId));
    prev.current = jobs;
    for (const g of gone)
      api.project(g.projectId).then(({ project }) => {
        const ok = !!project.lastRender && project.lastRender.at >= g.startedAt;
        setFinished((f) => [...f.filter((x) => x.projectId !== g.projectId), { projectId: g.projectId, ok, file: project.lastRender?.file, at: Date.now() }]);
      });
  }, [jobs]);
  useEffect(() => {
    const t = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, []);
  const key = jobs.map((j) => j.projectId).join(",");
  useEffect(() => {
    if (!jobs.length) return;
    api.projects().then((ps) => setNames(Object.fromEntries(ps.map((p) => [p.id, p.name]))));
  }, [key]);

  const latest = useMemo(() => {
    const m: Record<string, AppEvent> = {};
    for (const e of events) if (e.kind === "progress" && e.projectId) m[e.projectId] = e;
    return m;
  }, [events]);

  // Chat has its own indicator in the assistant panel; keep the dock for heavy work.
  const shown = jobs.filter((j) => j.name !== "chat");
  const results = finished.filter((r) => !jobs.some((j) => j.projectId === r.projectId));
  if (!shown.length && !results.length) return null;
  return (
    <div className="job-dock" role="status" aria-live="polite">
      {results.map((r) => (
        <div className={`job-card ${r.ok ? "done" : "failed"}`} key={`done-${r.projectId}`}>
          <div className="row between gap-8">
            <div className="row gap-8 grow">
              <span className="job-icon">
                <Icon name={r.ok ? "check" : "alert"} size={16} />
              </span>
              <div className="grow">
                <div className="job-title">{r.ok ? "Your video is ready" : "Export stopped"}</div>
                <div className="small subtle ellipsis">{names[r.projectId] ?? "Project"}</div>
              </div>
            </div>
            <Button variant="ghost" size="sm" iconOnly icon="x" aria-label="Dismiss" onClick={() => setFinished((f) => f.filter((x) => x.projectId !== r.projectId))} />
          </div>
          <div className="row gap-8" style={{ marginTop: 12 }}>
            {r.ok && r.file && (
              <a className="btn primary sm" href={`/files/projects/${r.projectId}/${r.file}`} download>
                <Icon name="down" size={16} />
                Download MP4
              </a>
            )}
            <Button size="sm" onClick={() => (open(r.projectId), setFinished((f) => f.filter((x) => x.projectId !== r.projectId)))}>
              {r.ok ? "Watch" : "Open project"}
            </Button>
          </div>
        </div>
      ))}
      {shown.map((j) => {
        const ev = latest[j.projectId];
        const pct = Math.round(Math.max(0.02, Math.min(1, ev?.progress ?? 0.02)) * 100);
        const secs = Math.round((Date.now() - j.startedAt) / 1000);
        const stage = ev?.message && !["started", "finished", "done"].includes(ev.message) ? ev.message : "Starting…";
        return (
          <div className="job-card" key={j.projectId}>
            <div className="row between gap-8">
              <div className="row gap-8 grow">
                <span className="job-icon">
                  <Icon name={j.name === "render" ? "film" : "sparkles"} size={16} />
                </span>
                <div className="grow">
                  <div className="job-title ellipsis">{LABEL[j.name] ?? j.name}</div>
                  <div className="small subtle ellipsis">{names[j.projectId] ?? "Project"}</div>
                </div>
              </div>
              <span className="job-pct">{pct}%</span>
            </div>
            <div className="job-bar">
              <div className="job-fill" style={{ width: `${pct}%` }} />
            </div>
            <div className="row between">
              <span className="small muted ellipsis">{stage}</span>
              <span className="small subtle">
                {Math.floor(secs / 60)}:{String(secs % 60).padStart(2, "0")}
              </span>
            </div>
            <div className="row gap-8" style={{ marginTop: 10 }}>
              <Button size="sm" onClick={() => open(j.projectId)}>
                Open
              </Button>
              <Button size="sm" variant="ghost" onClick={() => api.cancel(j.projectId)}>
                Cancel
              </Button>
            </div>
          </div>
        );
      })}
    </div>
  );
}
