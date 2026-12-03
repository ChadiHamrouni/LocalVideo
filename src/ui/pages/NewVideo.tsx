import { useState } from "react";
import { api, fileToBase64 } from "../api";
import { Button, Segmented } from "../components/ui";
import { Icon } from "../components/icons";

/** The whole "new video" flow: describe it, optionally drop media, pick a length. */
export function NewVideoPage({ created }: { created: (id: string) => void }) {
  const [prompt, setPrompt] = useState("");
  const [length, setLength] = useState(30);
  const [aspect, setAspect] = useState<"16:9" | "9:16" | "1:1">("16:9");
  const [files, setFiles] = useState<File[]>([]);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState("");

  const add = (list: FileList | null) => setFiles((f) => [...f, ...Array.from(list ?? []).filter((x) => /^(image|video)\//.test(x.type))]);

  async function create() {
    setErr("");
    try {
      setBusy("Reading your description…");
      const p = await api.createProject({ prompt, durationSec: length, aspect });
      for (let i = 0; i < files.length; i++) {
        setBusy(`Adding media ${i + 1} of ${files.length}…`);
        await api.uploadAsset(p.id, files[i].name, await fileToBase64(files[i]));
      }
      setBusy("Starting the storyboard…");
      await api.storyboard(p.id).catch(() => {}); // may be busy describing media; the editor shows it
      created(p.id);
    } catch (e: any) {
      setErr(e.message);
      setBusy(null);
    }
  }

  return (
    <div className="page new-video">
      <div className="page-head">
        <div>
          <h1>New video</h1>
          <p className="muted">Describe what you're launching. A local model writes the script, picks the scenes and voices it.</p>
        </div>
      </div>

      <div className="card prompt-box">
        <textarea
          className="textarea"
          autoFocus
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder={"What is it, who is it for, and what makes it worth watching?\n\nOnly real facts: the model won't invent numbers, customers or links."}
          onKeyDown={(e) => e.key === "Enter" && (e.ctrlKey || e.metaKey) && prompt.trim().length > 10 && !busy && create()}
        />
        <div className="prompt-foot">
          <span className="small muted">Length</span>
          <Segmented
            value={length}
            onChange={setLength}
            options={[
              { value: 15, label: "15s" },
              { value: 30, label: "30s" },
              { value: 60, label: "60s" },
              { value: 90, label: "90s" },
            ]}
          />
          <span className="small muted" style={{ marginLeft: 8 }}>
            Format
          </span>
          <Segmented
            value={aspect}
            onChange={setAspect}
            options={[
              { value: "16:9", label: "Landscape" },
              { value: "9:16", label: "Vertical" },
              { value: "1:1", label: "Square" },
            ]}
          />
          <Button variant="primary" icon="sparkles" disabled={prompt.trim().length < 10 || !!busy} loading={!!busy} onClick={create}>
            Create video
          </Button>
        </div>
      </div>
      {busy && <p className="small muted" style={{ marginTop: 12 }}>{busy}</p>}
      {err && <p className="error-text" style={{ marginTop: 12 }}>{err}</p>}

      <h2>Media (optional)</h2>
      <label
        className={`drop${over ? " over" : ""}`}
        onDragOver={(e) => (e.preventDefault(), setOver(true))}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => (e.preventDefault(), setOver(false), add(e.dataTransfer.files))}
      >
        <Icon name="upload" size={22} />
        <div className="grow">
          <div>Drop photos, clips or screenshots of your subject</div>
          <div className="small subtle">They become shots with camera moves. A vision model describes them for the script.</div>
        </div>
        <span className="btn sm">Browse</span>
        <input type="file" accept="image/*,video/*" multiple hidden onChange={(e) => add(e.target.files)} />
      </label>
      {files.length === 0 && (
        <p className="small muted" style={{ marginTop: 10 }}>
          Tip: without media, the video is drawn with words and icons. A few photos of your product, place or people make it look like yours.
        </p>
      )}
      {files.length > 0 && (
        <div className="chips">
          {files.map((f, i) => (
            <span className="chip" key={i}>
              <Icon name={f.type.startsWith("video") ? "film" : "image"} size={15} />
              <span className="ellipsis" style={{ maxWidth: 220 }}>
                {f.name}
              </span>
              <Button variant="ghost" size="sm" iconOnly icon="x" aria-label={`Remove ${f.name}`} onClick={() => setFiles((xs) => xs.filter((_, j) => j !== i))} />
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
