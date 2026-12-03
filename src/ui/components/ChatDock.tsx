import { useEffect, useRef, useState } from "react";
import { api, type Project } from "../api";
import { Button } from "./ui";
import { Icon } from "./icons";

const SUGGESTIONS = [
  "Change the colors to orange",
  "Make it 45 seconds",
  "Add a diagram of how it works",
  "Make the opening punchier",
  "Check the video for problems",
  "Make a cinematic launch film from my clips",
];

/** Plain text with **bold**, [label](https://url) links and bare URLs (links open in the browser). */
function RichText({ text }: { text: string }) {
  const parts: React.ReactNode[] = [];
  const re = /\*\*([^*]+)\*\*|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s)]+)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    if (m[1] !== undefined) parts.push(<strong key={m.index}>{m[1]}</strong>);
    else {
      const href = m[3] ?? m[4];
      parts.push(
        <a key={m.index} href={href} target="_blank" rel="noreferrer">
          {m[2] ?? href}
        </a>,
      );
    }
    last = m.index + m[0].length;
  }
  parts.push(text.slice(last));
  return <>{parts}</>;
}

/**
 * The assistant: the main way to make and change a video, by typing. The conversation is stored with the
 * project and replayed to the model, so follow-ups like "now make it shorter" keep their context.
 * `docked`: it fills its panel in the editor (always open); otherwise it floats as a bubble.
 */
export function ChatDock({ project, job, progressMsg, onChanged, docked = false }: { project: Project; job: string | null; progressMsg?: string; onChanged: () => void; docked?: boolean }) {
  const [open, setOpen] = useState(() => docked || localStorage.getItem("lr-chat-open") === "1");
  const [text, setText] = useState("");
  const [err, setErr] = useState("");
  const [sending, setSending] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  const thinking = job === "chat" || sending;
  const msgs = project.chat ?? [];

  useEffect(() => {
    if (!docked) localStorage.setItem("lr-chat-open", open ? "1" : "0");
  }, [open, docked]);
  useEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight, behavior: "smooth" });
  }, [msgs.length, thinking, open]);

  async function send(message: string) {
    const m = message.trim();
    if (!m || thinking) return;
    setErr("");
    setSending(true);
    setText("");
    try {
      await api.chat(project.id, m);
      onChanged();
    } catch (e: any) {
      setErr(e.message);
      setText(m);
    } finally {
      setSending(false);
    }
  }

  if (!open && !docked)
    return (
      <button className="chat-bubble" onClick={() => setOpen(true)} aria-label="Open assistant">
        <Icon name="sparkles" size={22} />
        {thinking && <span className="chat-bubble-dot" />}
      </button>
    );

  return (
    <section className={docked ? "chat-docked" : "chat-panel"} aria-label="Assistant">
      <header className="chat-head">
        <div className="row gap-8">
          <span className="chat-avatar">
            <Icon name="sparkles" size={15} />
          </span>
          <div>
            <div className="chat-title">Assistant</div>
            <div className="small subtle">Tell me what to make or change</div>
          </div>
        </div>
        <div className="row gap-4">
          {msgs.length > 0 && <Button variant="ghost" size="sm" iconOnly icon="trash" aria-label="Clear conversation" title="Clear conversation" onClick={() => api.clearChat(project.id).then(onChanged)} />}
          {!docked && <Button variant="ghost" size="sm" iconOnly icon="x" aria-label="Close assistant" onClick={() => setOpen(false)} />}
        </div>
      </header>

      <div className="chat-list" ref={list}>
        {msgs.length === 0 && (
          <div className="chat-empty">
            <p className="muted">Ask me anything about this video. I can rewrite scenes, add diagrams, change colors, length or format, adjust voice and music, check every frame, and export.</p>
            <div className="chat-suggest">
              {(project.scenes.length ? SUGGESTIONS : ["Write the storyboard from my brief", ...SUGGESTIONS]).map((s) => (
                <button key={s} onClick={() => send(s)} disabled={thinking}>
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={`msg ${m.role}`}>
            <div className="msg-body">
              <RichText text={m.content} />
            </div>
            {m.actions?.length > 0 && (
              <ul className="msg-actions">
                {m.actions.map((a, k) => (
                  <li key={k}>
                    <Icon name="check" size={13} />
                    {a}
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
        {thinking && (
          <div className="msg assistant">
            <div className="msg-body typing">
              <span className="dots">
                <i />
                <i />
                <i />
              </span>
              {progressMsg && progressMsg !== "started" ? progressMsg : "Thinking"}
            </div>
          </div>
        )}
      </div>

      {err && <div className="chat-err">{err}</div>}
      <form
        className="chat-input"
        onSubmit={(e) => {
          e.preventDefault();
          send(text);
        }}
      >
        <textarea
          rows={1}
          value={text}
          placeholder={job && job !== "chat" ? "Waiting for the current task to finish…" : "Ask anything…"}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && (e.preventDefault(), send(text))}
        />
        <Button type="submit" variant="primary" iconOnly icon="up" aria-label="Send" disabled={!text.trim() || thinking || (!!job && job !== "chat")} />
      </form>
    </section>
  );
}
