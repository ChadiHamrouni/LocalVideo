import { useEffect, useState } from "react";
import { api, type Project } from "../api";
import { Button, fullDate, timeAgo } from "../components/ui";
import { Icon } from "../components/icons";

export function ProjectsPage({ open, newVideo }: { open: (id: string) => void; newVideo: () => void }) {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [err, setErr] = useState("");
  const [, tick] = useState(0);

  const load = () => api.projects().then(setProjects).catch((e) => setErr(e.message));
  useEffect(() => {
    load();
    const t = setInterval(() => tick((n) => n + 1), 30_000); // keep "edited x min ago" fresh
    return () => clearInterval(t);
  }, []);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Projects</h1>
          <p className="muted">Your videos, most recently edited first.</p>
        </div>
        <Button variant="primary" icon="plus" onClick={newVideo}>
          New video
        </Button>
      </div>
      {err && <p className="error-text">{err}</p>}
      {projects && projects.length === 0 && (
        <div className="card empty">
          <h3>No videos yet</h3>
          <p className="muted" style={{ marginTop: 6 }}>
            Describe what you're launching and LocalReel writes, voices and renders it on your machine.
          </p>
          <Button variant="primary" icon="plus" onClick={newVideo}>
            Create your first video
          </Button>
        </div>
      )}
      <div className="project-list">
        {projects?.map((p) => {
          const secs = p.scenes.reduce((a, s) => a + s.duration, 0);
          return (
            <div key={p.id} className="project-row" role="button" tabIndex={0} onClick={() => open(p.id)} onKeyDown={(e) => e.key === "Enter" && open(p.id)}>
              <div className="project-thumb">
                <Icon name="film" size={18} />
              </div>
              <div className="grow">
                <div className="name ellipsis">{p.name}</div>
                <div className="meta">
                  {p.scenes.length ? `${p.scenes.length} scenes · ${Math.round(secs)}s` : "No scenes yet"} · {p.aspect}
                  {p.lastRender && " · rendered"}
                </div>
              </div>
              <div className="when" title={`Last edited ${fullDate(p.updatedAt)}\nCreated ${fullDate(p.createdAt)}`}>
                Edited {timeAgo(p.updatedAt)}
                <span className="subtle">{fullDate(p.updatedAt)}</span>
              </div>
              <Button
                variant="ghost"
                size="sm"
                iconOnly
                icon="trash"
                aria-label={`Delete ${p.name}`}
                title="Delete"
                onClick={(e) => {
                  e.stopPropagation();
                  if (confirm(`Delete "${p.name}"? This removes its scenes, audio and renders.`)) api.deleteProject(p.id).then(load);
                }}
              />
            </div>
          );
        })}
      </div>
    </div>
  );
}
