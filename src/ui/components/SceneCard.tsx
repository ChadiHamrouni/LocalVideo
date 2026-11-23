import { useEffect, useState } from "react";
import { api, type CatalogBlock, type Project, type Scene } from "../api";
import { AudioPlayer } from "./AudioPlayer";
import { Button, Field, Select, type Option } from "./ui";
import { Icon } from "./icons";
import { ICON_NAMES, iconSvg } from "../../backend/catalog/icons";

interface Props {
  project: Project;
  scene: Scene;
  index: number;
  start: number;
  catalog: CatalogBlock[];
  busy: boolean;
  open: boolean;
  onToggle: () => void;
  onSeek: () => void;
  onChanged: () => void;
  onError: (s: string) => void;
}

const TRANSITIONS: Option[] = [
  { value: "cut", label: "Cut", group: "Fast" },
  { value: "flash", label: "Flash", group: "Fast" },
  { value: "whip-left", label: "Whip left", group: "Fast" },
  { value: "whip-right", label: "Whip right", group: "Fast" },
  { value: "whip-up", label: "Whip up", group: "Fast" },
  { value: "glitch", label: "Glitch", group: "Fast" },
  { value: "blur-cut", label: "Blur cut", group: "Fast" },
  { value: "blur", label: "Blur dissolve", group: "Smooth" },
  { value: "fade", label: "Crossfade", group: "Smooth" },
  { value: "dissolve", label: "Film dissolve", group: "Smooth" },
  { value: "fade-black", label: "Dip to black", group: "Smooth" },
  { value: "zoom", label: "Zoom", group: "Graphic" },
  { value: "pixel", label: "Pixelate", group: "Graphic" },
  { value: "circle", label: "Iris", group: "Graphic" },
  { value: "radial", label: "Clock wipe", group: "Graphic" },
  { value: "wipe", label: "Wipe", group: "Graphic" },
  { value: "squeeze", label: "Squeeze", group: "Graphic" },
  { value: "cover", label: "Slide over", group: "Graphic" },
  { value: "diagonal", label: "Diagonal", group: "Graphic" },
];

export function SceneCard({ project, scene, index, start, catalog, busy, open, onToggle, onSeek, onChanged, onError }: Props) {
  const [props, setProps] = useState<any>(scene.props);
  const [narration, setNarration] = useState(scene.narration);
  useEffect(() => {
    setProps(scene.props);
    setNarration(scene.narration);
  }, [scene.props, scene.narration]);

  const dirty = JSON.stringify(props) !== JSON.stringify(scene.props) || narration !== scene.narration;
  const run = (fn: () => Promise<unknown>) => async () => {
    try {
      await fn();
      onChanged();
    } catch (e: any) {
      onError(e.message);
    }
  };
  const order = project.scenes.map((s) => s.id);
  const move = (d: number) => {
    const j = index + d;
    if (j < 0 || j >= order.length) return;
    [order[index], order[j]] = [order[j], order[index]];
    return run(() => api.reorder(project.id, order))();
  };
  const templates: Option[] = [
    ...catalog.filter((b) => b.purposes.includes(scene.purpose)).map((b) => ({ value: b.id, label: b.name, group: "Suggested" })),
    ...catalog.filter((b) => !b.purposes.includes(scene.purpose)).map((b) => ({ value: b.id, label: b.name, group: "Other templates" })),
  ];
  const issues = scene.issues;
  const warnings = issues.filter((i) => i.severity !== "info").length;

  return (
    <div className={`scene${open ? " open" : ""}`}>
      <div className="scene-head" onClick={onToggle}>
        <span className="scene-no">{String(index + 1).padStart(2, "0")}</span>
        <div className="grow">
          <div className="scene-title ellipsis">{scene.message}</div>
          <div className="scene-kind">
            {scene.purpose} · {catalog.find((b) => b.id === scene.block)?.name ?? scene.block}
          </div>
        </div>
        {dirty && (
          <div className="row gap-4" onClick={(e) => e.stopPropagation()}>
            <Button variant="ghost" size="sm" onClick={() => (setProps(scene.props), setNarration(scene.narration))}>
              Discard
            </Button>
            <Button variant="primary" size="sm" onClick={run(() => api.patchScene(project.id, scene.id, { props, narration }))}>
              Save
            </Button>
          </div>
        )}
        {!dirty && warnings > 0 && <span className="badge warn">{warnings}</span>}
        <span className="scene-time">
          {start.toFixed(1)}s · {scene.duration.toFixed(1)}s
        </span>
        <Button variant="ghost" size="sm" iconOnly icon="play" aria-label="Show in preview" title="Show in preview" onClick={(e) => (e.stopPropagation(), onSeek())} />
      </div>

      {open && (
        <div className="scene-body">
          <div className="scene-tools">
            <Select value={scene.block} options={templates} size="sm" disabled={busy} ariaLabel="Template" onChange={(v) => run(() => api.regenerateScene(project.id, scene.id, v))()} />
            {index > 0 ? (
              <Select value={scene.transition} options={TRANSITIONS} size="sm" ariaLabel="Transition in" onChange={(v) => run(() => api.patchScene(project.id, scene.id, { transition: v }))()} />
            ) : (
              <span />
            )}
            <div className="row gap-4">
              <Button variant="ghost" size="sm" iconOnly icon="up" aria-label="Move up" disabled={index === 0} onClick={() => move(-1)} />
              <Button variant="ghost" size="sm" iconOnly icon="down" aria-label="Move down" disabled={index === project.scenes.length - 1} onClick={() => move(1)} />
              <Button variant="ghost" size="sm" iconOnly icon="refresh" aria-label="Rewrite scene" title="Rewrite this scene" disabled={busy} onClick={run(() => api.regenerateScene(project.id, scene.id))} />
              <Button variant="danger" size="sm" iconOnly icon="trash" aria-label="Delete scene" onClick={() => confirm("Delete this scene?") && run(() => api.deleteScene(project.id, scene.id))()} />
            </div>
          </div>

          <PropsEditor value={props} onChange={setProps} assets={project.assets.map((a) => ({ id: a.id, label: a.caption || a.id }))} />

          <div className="voice-block">
            <Field label="Voice-over">
              <textarea className="textarea" rows={2} value={narration} onChange={(e) => setNarration(e.target.value)} />
            </Field>
            {scene.audio && (
              <AudioPlayer
                src={`/files/projects/${project.id}/${scene.audio.file}`}
                seed={scene.audio.file}
                extra={
                  scene.audio.wer !== undefined ? (
                    <span className={`badge ${scene.audio.wer > 0.2 ? "warn" : "ok"}`} title={`Heard: “${scene.audio.transcript}”`}>
                      <Icon name="check" size={13} />
                      {Math.round((1 - scene.audio.wer) * 100)}% match
                    </span>
                  ) : undefined
                }
              />
            )}
          </div>

          {issues.length > 0 && (
            <div className="issues">
              {issues.map((i, k) => (
                <div key={k} className={`issue ${i.severity}`}>
                  <Icon name="alert" size={15} />
                  <span>{i.message}</span>
                </div>
              ))}
              <div>
                <Button size="sm" icon="wand" disabled={busy} onClick={run(() => api.autofixScene(project.id, scene.id))}>
                  Fix with AI
                </Button>
              </div>
            </div>
          )}

        </div>
      )}
    </div>
  );
}

/** Generic editor driven by the shape of the props (blocks are schema-defined on the backend). */
function PropsEditor({ value, onChange, assets }: { value: any; onChange: (v: any) => void; assets: Array<{ id: string; label: string }> }) {
  if (Array.isArray(value)) {
    return (
      <div className="prop-array">
        {value.map((item, i) => (
          <div key={i} className="prop-item">
            <PropsEditor value={item} assets={assets} onChange={(v) => onChange(value.map((x, j) => (j === i ? v : x)))} />
            {value.length > 1 && <Button variant="ghost" size="sm" iconOnly icon="x" aria-label="Remove item" onClick={() => onChange(value.filter((_, j) => j !== i))} />}
          </div>
        ))}
        {value.length < 5 && value.length > 0 && typeof value[0] === "object" && (
          <div>
            <Button variant="ghost" size="sm" icon="plus" onClick={() => onChange([...value, structuredClone(value[value.length - 1])])}>
              Add item
            </Button>
          </div>
        )}
      </div>
    );
  }
  if (value && typeof value === "object") {
    const label = (k: string) => k.replace(/([A-Z])/g, " $1").replace(/^./, (c) => c.toUpperCase());
    return (
      <div className="prop-obj">
        {Object.entries(value).map(([k, v]) => {
          const wide = k === "code" || (typeof v === "string" && v.length > 60) || Array.isArray(v) || (v && typeof v === "object");
          return (
            <Field key={k} label={label(k)} wide={!!wide}>
              {k === "icon" ? (
                // Icons are a fixed set; a dropdown with a preview instead of a free-text name.
                <Select
                  value={String(v)}
                  onChange={(nv) => onChange({ ...value, [k]: nv })}
                  options={ICON_NAMES.map((n) => ({
                    value: n,
                    label: (
                      <span className="row gap-8">
                        <span className="icon-prev" dangerouslySetInnerHTML={{ __html: iconSvg(n, 16, 1.8) }} />
                        {n.replace(/-/g, " ")}
                      </span>
                    ),
                  }))}
                />
              ) : k === "asset" ? (
                <Select value={String(v)} onChange={(nv) => onChange({ ...value, [k]: nv })} options={[{ value: "none", label: "None" }, ...assets.map((a) => ({ value: a.id, label: a.label }))]} />
              ) : typeof v === "number" ? (
                <input className="input" type="number" value={v} onChange={(e) => onChange({ ...value, [k]: Number(e.target.value) })} />
              ) : typeof v === "string" ? (
                k === "code" || v.length > 60 ? (
                  <textarea className={`textarea${k === "code" ? " mono" : ""}`} rows={k === "code" ? 6 : 2} value={v} onChange={(e) => onChange({ ...value, [k]: e.target.value })} />
                ) : (
                  <input className="input" value={v} onChange={(e) => onChange({ ...value, [k]: e.target.value })} />
                )
              ) : (
                <PropsEditor value={v} assets={assets} onChange={(nv) => onChange({ ...value, [k]: nv })} />
              )}
            </Field>
          );
        })}
      </div>
    );
  }
  return null;
}
