import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, fileToBase64, type AppEvent, type CatalogBlock, type Project } from "../api";
import { SceneCard } from "../components/SceneCard";
import { Player, type PlayerHandle } from "../components/Player";
import { Button, timeAgo, fullDate } from "../components/ui";
import { Icon } from "../components/icons";
import { ChatDock } from "../components/ChatDock";
import { AssetViewer } from "../components/AssetViewer";

/**
 * NLE layout (Premiere / Vegas): inspector top-left, program monitor top-right, media bin bottom-left,
 * timeline bottom-right. The page never scrolls; every panel scrolls inside itself.
 */
export function EditorPage({ id, events, back }: { id: string; events: AppEvent[]; back: () => void }) {
  const [project, setProject] = useState<Project | null>(null);
  const [job, setJob] = useState<string | null>(null);
  const [catalog, setCatalog] = useState<CatalogBlock[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [tab, setTab] = useState<"scene" | "export" | "activity">("scene");
  const [viewing, setViewing] = useState<string | null>(null);
  const [err, setErr] = useState("");
  const player = useRef<PlayerHandle>(null);

  const load = useCallback(
    () =>
      api
        .project(id)
        .then((r) => {
          setProject(r.project);
          setJob(r.job);
        })
        .catch((e) => setErr(e.message)),
    [id],
  );
  useEffect(() => {
    load();
    api.catalog().then(setCatalog);
  }, [load]);

  const mine = useMemo(() => events.filter((e) => e.projectId === id), [events, id]);
  const lastTs = mine[mine.length - 1]?.ts;
  useEffect(() => {
    if (lastTs) load();
  }, [lastTs, load]);
  const progress = [...mine].reverse().find((e) => e.kind === "progress");

  const act = (fn: () => Promise<unknown>) => async () => {
    setErr("");
    try {
      await fn();
      await load();
    } catch (e: any) {
      setErr(e.message);
    }
  };

  if (!project)
    return (
      <div className="page">
        {err ? (
          <div className="card empty">
            <h3>This project isn't available</h3>
            <p className="muted small" style={{ marginTop: 6 }}>
              {err}
            </p>
            <Button icon="back" onClick={back}>
              Back to projects
            </Button>
          </div>
        ) : (
          <p className="muted">Loading…</p>
        )}
      </div>
    );
  const total = project.scenes.reduce((a, s) => a + s.duration, 0);
  const starts = project.scenes.map((_, i) => project.scenes.slice(0, i).reduce((a, s) => a + s.duration, 0));
  const busy = !!job;
  const issueCount = project.scenes.reduce((a, s) => a + s.issues.filter((i) => i.severity !== "info").length, 0);
  const empty = project.scenes.length === 0;
  const exporting = job === "render";
  const pct = Math.round(Math.max(0.02, Math.min(1, progress?.progress ?? 0.02)) * 100);
  const stage = progress?.message && !["started", "finished", "done"].includes(progress.message) ? progress.message : "Starting";
  const selIndex = Math.max(0, project.scenes.findIndex((s) => s.id === selected));
  const sel = project.scenes[selIndex];
  const pick = (i: number) => {
    setSelected(project.scenes[i].id);
    setTab("scene");
    player.current?.seek(starts[i] + Math.min(0.6, project.scenes[i].duration / 2));
  };
  const viewed = project.assets.find((a) => a.id === viewing);

  return (
    <div className="editor">
      <header className="editor-head">
        <Button variant="ghost" iconOnly icon="back" aria-label="Back to projects" onClick={back} />
        <div className="grow">
          <div className="title ellipsis">{project.name}</div>
          <div className="meta">
            <span>{project.scenes.length} shots</span>·<span>{Math.round(total)}s</span>·<span>{project.aspect}</span>·<span className="capitalize">{project.theme.look ?? "clean"}</span>·
            <span title={fullDate(project.updatedAt)}>Edited {timeAgo(project.updatedAt)}</span>
            {issueCount > 0 && <span className="badge warn">{issueCount} to fix</span>}
          </div>
        </div>
        <div className="row gap-8">
          <Button variant="primary" icon={exporting ? undefined : "film"} loading={exporting} disabled={busy || empty} onClick={act(() => api.render(id))} style={{ minWidth: 150 }}>
            {exporting ? `Exporting ${pct}%` : "Export video"}
          </Button>
          <Button variant="danger" className={busy ? "" : "hidden"} onClick={act(() => api.cancel(id))}>
            Cancel
          </Button>
        </div>
        {busy && (
          <div className="jobline" role="progressbar" aria-valuenow={Math.round((progress?.progress ?? 0) * 100)}>
            <div className="fill" style={{ width: `${Math.round(Math.max(0.03, progress?.progress ?? 0.03) * 100)}%` }} />
          </div>
        )}
      </header>
      {err && (
        <div className="banner" role="alert">
          <Icon name="alert" size={17} />
          {err}
        </div>
      )}

      <div className="nle">
        {/* ---- inspector (top-left) */}
        <section className="panel inspector" aria-label="Inspector">
          <div className="panel-tabs" role="tablist">
            {(
              [
                ["scene", empty ? "Storyboard" : `Shot ${selIndex + 1}`],
                ["export", exporting ? `Export ${pct}%` : "Export"],
                ["activity", "Activity"],
              ] as const
            ).map(([k, label]) => (
              <button key={k} role="tab" aria-selected={tab === k} className={`panel-tab${tab === k ? " on" : ""}`} onClick={() => setTab(k)}>
                {label}
              </button>
            ))}
          </div>
          <div className="panel-body">
            {tab === "scene" &&
              (empty ? (
                <div className="empty-note">
                  <h3>{busy ? "Writing your storyboard…" : "No shots yet"}</h3>
                  <p className="muted small">{busy ? "Shots appear on the timeline as they are written." : "Write it from your brief, or ask the assistant for anything."}</p>
                  {!busy && (
                    <Button variant="primary" icon="wand" onClick={act(() => api.storyboard(id))}>
                      Write storyboard
                    </Button>
                  )}
                </div>
              ) : (
                sel && (
                  <SceneCard
                    key={sel.id}
                    project={project}
                    scene={sel}
                    index={selIndex}
                    start={starts[selIndex]}
                    catalog={catalog}
                    busy={busy}
                    open
                    onToggle={() => {}}
                    onSeek={() => player.current?.seek(starts[selIndex] + Math.min(1.5, sel.duration / 2))}
                    onChanged={load}
                    onError={setErr}
                  />
                )
              ))}
            {tab === "export" &&
              (exporting ? (
                <div className="export-card">
                  <div className="row between">
                    <h3>Exporting your video</h3>
                    <span className="job-pct">{pct}%</span>
                  </div>
                  <div className="job-bar">
                    <div className="job-fill" style={{ width: `${pct}%` }} />
                  </div>
                  <p className="small muted">{stage}. Keep editing; the download appears here when it's done.</p>
                </div>
              ) : project.lastRender ? (
                <div className="export-card">
                  <div className="row between">
                    <div>
                      <h3>Your video</h3>
                      <p className="small subtle" title={fullDate(project.lastRender.at)}>
                        Exported {timeAgo(project.lastRender.at)} · {project.aspect} · MP4
                      </p>
                    </div>
                    <a className="btn primary" href={`/files/projects/${id}/${project.lastRender.file}`} download>
                      <Icon name="down" size={17} />
                      Download
                    </a>
                  </div>
                  <video className="render-video" controls src={`/files/projects/${id}/${project.lastRender.file}?v=${project.lastRender.at}`} />
                  {project.updatedAt > project.lastRender.at + 2000 && <p className="small subtle">You've edited since this export. Export again to include the changes.</p>}
                </div>
              ) : (
                <div className="empty-note">
                  <h3>Not exported yet</h3>
                  <p className="muted small">Export the video to get an MP4 you can download.</p>
                </div>
              ))}
            {tab === "activity" && (
              <div className="log-lines">
                {mine
                  .filter((e) => e.kind === "log")
                  .slice(-120)
                  .reverse()
                  .map((e, i) => (
                    <div key={i} className={`log-line ${e.level}`}>
                      <span className="subtle">{new Date(e.ts).toLocaleTimeString()}</span> {e.message}
                    </div>
                  ))}
              </div>
            )}
          </div>
        </section>

        {/* ---- program monitor (top-right) */}
        <section className="panel program" aria-label="Program monitor">
          <div className="panel-title">
            <span>Program</span>
            <span className="subtle small">{Math.round(total)}s</span>
          </div>
          <div className="program-body">
            <Player ref={player} project={project} />
          </div>
        </section>

        {/* ---- media bin (bottom-left) */}
        <MediaBin project={project} onView={setViewing} onChanged={load} onError={setErr} />

        {/* ---- timeline (bottom-right) */}
        <Timeline project={project} starts={starts} total={total} selected={sel?.id ?? null} onPick={pick} />
      </div>

      {viewed && (
        <AssetViewer
          project={project}
          asset={viewed}
          onClose={() => setViewing(null)}
          onDelete={() => api.deleteAsset(project.id, viewed.id).then(() => (setViewing(null), load()))}
        />
      )}
      <ChatDock project={project} job={job} progressMsg={job === "chat" ? progress?.message : undefined} onChanged={load} />
    </div>
  );
}

function MediaBin({ project, onView, onChanged, onError }: { project: Project; onView: (id: string) => void; onChanged: () => void; onError: (s: string) => void }) {
  const [over, setOver] = useState(false);
  async function upload(files: FileList | null) {
    for (const f of Array.from(files ?? [])) {
      try {
        await api.uploadAsset(project.id, f.name, await fileToBase64(f));
      } catch (e: any) {
        onError(e.message);
      }
    }
    onChanged();
  }
  const used = new Set(project.scenes.flatMap((s) => [(s.props as any).asset, ...(((s.props as any).assets as string[]) ?? [])]));
  return (
    <section
      className={`panel media${over ? " over" : ""}`}
      aria-label="Media"
      onDragOver={(e) => (e.preventDefault(), setOver(true))}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => (e.preventDefault(), setOver(false), upload(e.dataTransfer.files))}
    >
      <div className="panel-title">
        <span>
          Media <span className="subtle">{project.assets.length}</span>
        </span>
        <label className="btn sm" title="Add images or videos (or drop them here)">
          <Icon name="upload" size={15} />
          Add
          <input type="file" accept="image/*,video/*" multiple hidden onChange={(e) => upload(e.target.files)} />
        </label>
      </div>
      <div className="panel-body">
        {project.assets.length === 0 ? (
          <p className="small subtle" style={{ padding: 6 }}>
            Drop screenshots or recordings here. Footage and photos the assistant finds appear here too.
          </p>
        ) : (
          <div className="bin-grid">
            {project.assets.map((a) => (
              <button key={a.id} className="bin-item" onClick={() => onView(a.id)} title={a.caption || a.id}>
                <div className="bin-thumb">
                  {a.kind === "image" ? <img src={`/files/projects/${project.id}/${a.file}`} alt="" loading="lazy" /> : <video src={`/files/projects/${project.id}/${a.file}#t=2`} preload="metadata" muted />}
                  {a.kind === "video" && (
                    <span className="bin-kind">
                      <Icon name="film" size={12} />
                    </span>
                  )}
                  {used.has(a.id) && <span className="bin-used" title="Used in the video" />}
                </div>
                <span className="bin-cap ellipsis">{a.caption || (a.kind === "video" ? "Clip" : "Image")}</span>
              </button>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}

const MIN_PPS = 12;
const MAX_PPS = 220;

function Timeline({ project, starts, total, selected, onPick }: { project: Project; starts: number[]; total: number; selected: string | null; onPick: (i: number) => void }) {
  const [pps, setPps] = useState(() => Number(localStorage.getItem("lr-tl-zoom")) || 48); // pixels per second
  useEffect(() => localStorage.setItem("lr-tl-zoom", String(pps)), [pps]);
  const assets = new Map(project.assets.map((a) => [a.id, a]));
  const width = Math.max(1, total) * pps;
  const tick = pps >= 80 ? 1 : pps >= 30 ? 2 : 5;
  const thumb = (s: Project["scenes"][number]) => {
    const p = s.props as any;
    const a = assets.get(p.asset) ?? assets.get((p.assets ?? [])[0]);
    if (!a) return null;
    const url = `/files/projects/${project.id}/${a.file}`;
    return a.kind === "video" ? <video src={`${url}#t=${(p.start ?? 0) + 0.5}`} preload="metadata" muted /> : <img src={url} alt="" loading="lazy" />;
  };
  return (
    <section className="panel timeline-panel" aria-label="Timeline">
      <div className="panel-title">
        <span>Timeline</span>
        <div className="row gap-8 small subtle">
          <Icon name="eye" size={14} />
          <input
            className="tl-zoom"
            type="range"
            min={MIN_PPS}
            max={MAX_PPS}
            value={pps}
            onChange={(e) => setPps(Number(e.target.value))}
            aria-label="Timeline zoom"
          />
        </div>
      </div>
      <div className="tl-scroll">
        <div className="tl-heads">
          <div className="tl-head ruler-h" />
          <div className="tl-head">V1</div>
          <div className="tl-head">A1</div>
          <div className="tl-head">A2</div>
        </div>
        <div className="tl-area" style={{ width: width + 40 }}>
          <div className="tl-ruler">
            {Array.from({ length: Math.floor(total / tick) + 1 }, (_, k) => (
              <span key={k} style={{ left: k * tick * pps }}>
                {Math.floor((k * tick) / 60)}:{String((k * tick) % 60).padStart(2, "0")}
              </span>
            ))}
          </div>
          <div className="tl-track">
            {project.scenes.map((s, i) => (
              <button
                key={s.id}
                className={`tl-clip${s.id === selected ? " on" : ""}${s.issues.some((x) => x.severity !== "info") ? " warn" : ""}`}
                style={{ left: starts[i] * pps, width: Math.max(8, s.duration * pps - 2) }}
                onClick={() => onPick(i)}
                title={`${i + 1}. ${s.message} (${s.duration.toFixed(1)}s)`}
              >
                <span className="tl-thumb">{thumb(s)}</span>
                <span className="tl-label">
                  <b>{i + 1}</b> {s.block}
                </span>
              </button>
            ))}
          </div>
          <div className="tl-track audio">
            {project.scenes.map((s, i) =>
              s.narration ? (
                <div key={s.id} className="tl-vo" style={{ left: starts[i] * pps, width: Math.max(10, (s.audio?.duration ?? s.duration) * pps) }} title={s.narration}>
                  {s.narration}
                </div>
              ) : null,
            )}
          </div>
          <div className="tl-track audio">{project.scenes.length > 0 && <div className="tl-music" style={{ left: 0, width }}>Music</div>}</div>
        </div>
      </div>
    </section>
  );
}
