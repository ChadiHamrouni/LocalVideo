import { useEffect } from "react";
import type { Project } from "../api";
import { Button } from "./ui";
import { Icon } from "./icons";

type Asset = Project["assets"][number];

/** Full-size view of one media item: image or playable clip, with provenance and where it's used. */
export function AssetViewer({ project, asset, onClose, onDelete }: { project: Project; asset: Asset; onClose: () => void; onDelete: () => void }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  const url = `/files/projects/${project.id}/${asset.file}`;
  const usedIn = project.scenes
    .map((s, i) => ({ i, s }))
    .filter(({ s }) => (s.props as any).asset === asset.id || ((s.props as any).assets ?? []).includes(asset.id))
    .map(({ i }) => i + 1);
  return (
    <div className="modal-back" onClick={onClose} role="dialog" aria-modal="true" aria-label="Media viewer">
      <div className="modal viewer" onClick={(e) => e.stopPropagation()}>
        <div className="viewer-media">
          {asset.kind === "video" ? <video src={url + "#t=1"} controls autoPlay muted loop playsInline /> : <img src={url} alt={asset.caption} />}
        </div>
        <div className="viewer-info">
          <div className="row between">
            <span className="badge">{asset.kind === "video" ? "Clip" : "Image"}</span>
            <Button variant="ghost" size="sm" iconOnly icon="x" aria-label="Close" onClick={onClose} />
          </div>
          <h3 style={{ marginTop: 10 }}>{asset.caption || asset.id}</h3>
          <dl className="viewer-meta">
            {asset.width && asset.height ? (
              <>
                <dt>Size</dt>
                <dd>
                  {asset.width} × {asset.height}
                </dd>
              </>
            ) : null}
            <dt>Used in</dt>
            <dd>{usedIn.length ? `Scene${usedIn.length > 1 ? "s" : ""} ${usedIn.join(", ")}` : "Not used"}</dd>
            {asset.license && (
              <>
                <dt>License</dt>
                <dd>{asset.license}</dd>
              </>
            )}
            {asset.credit && (
              <>
                <dt>Credit</dt>
                <dd>{asset.credit}</dd>
              </>
            )}
            {asset.source && (
              <>
                <dt>Source</dt>
                <dd>
                  <a href={asset.source} target="_blank" rel="noreferrer" className="ellipsis" style={{ display: "block" }}>
                    {asset.source}
                  </a>
                </dd>
              </>
            )}
          </dl>
          <div className="row gap-8" style={{ marginTop: "auto" }}>
            <a className="btn sm" href={url} download>
              <Icon name="down" size={15} />
              Download
            </a>
            <Button variant="danger" size="sm" icon="trash" onClick={() => confirm(usedIn.length ? "This media is used in the video. Remove it anyway?" : "Remove this media?") && onDelete()}>
              Remove
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
