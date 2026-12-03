import type { ReactNode } from "react";
import { Icon } from "./icons";

/**
 * Says what's wrong and what to do about it, in the user's terms: the installed app restarts its own services, a dev
 * run starts them with npm scripts. Shows the first problem only (fixing it often clears the ones after it).
 */
export function StatusBanner({ health, openModels }: { health: any; openModels: () => void }) {
  const problem = describe(health, openModels);
  if (!problem) return null;
  return (
    <div className="banner" role="status">
      <Icon name="alert" size={17} />
      <div className="banner-text">{problem}</div>
    </div>
  );
}

const DEV = import.meta.env.DEV;
const cmd = (c: string) => <code className="banner-cmd">{c}</code>;
const reopen = "Close LocalReel and open it again.";
const logHint = (logs: string | null | undefined, file: string) =>
  logs ? <> If it keeps happening, the details are in {cmd(`${logs}\\${file}`)}.</> : null;

function describe(health: any, openModels: () => void): ReactNode {
  if (health === undefined) return null; // first check still running
  if (health === null)
    return DEV ? <>The LocalReel backend isn't reachable. Start it with {cmd("npm run dev")}.</> : <>LocalReel's background service stopped. {reopen}</>;

  const { ollama, ai, sidecar, logs } = health;
  if (!ollama?.ok)
    return (
      <>
        Ollama isn't running, so LocalReel can't write or edit videos. Open the <b>Ollama</b> app from the Start menu and leave it running
        (not installed yet? get it from{" "}
        <a href="https://ollama.com/download" target="_blank" rel="noreferrer">
          ollama.com
        </a>
        ). This message goes away by itself
        {ollama?.url && !/^https?:\/\/(127\.0\.0\.1|localhost):11434\/?$/.test(ollama.url) ? <>; LocalReel looks for it at {cmd(ollama.url)}</> : null}.
      </>
    );

  const missing: string[] = ollama.missing ?? [];
  if (missing.length) {
    const roleModel = missing.some((m) => (ollama.roleModels ?? []).includes(m));
    return (
      <>
        Ollama doesn't have {missing.length === 1 ? "a model" : "models"} LocalReel needs. Open a terminal and run{" "}
        {missing.map((m, i) => (
          <span key={m}>
            {i > 0 && " and "}
            {cmd(`ollama pull ${m}`)}
          </span>
        ))}
        {roleModel ? (
          <>
            , or pick a model you already have on the{" "}
            <a href="#/models" onClick={(e) => (e.preventDefault(), openModels())}>
              Models
            </a>{" "}
            page
          </>
        ) : null}
        .
      </>
    );
  }

  if (!ai?.ok)
    return DEV ? (
      <>The AI service isn't running, so writing, editing and the assistant are unavailable. Start it with {cmd("npm run dev:ai")}.</>
    ) : (
      <>
        LocalReel's AI service stopped, so writing, editing and the assistant are unavailable. {reopen}
        {logHint(logs, "ai.log")}
      </>
    );

  if (!sidecar?.ok)
    return DEV ? (
      <>The speech service isn't running, so voice-overs can't be recorded or checked. Start it with {cmd("npm run dev:sidecar")}.</>
    ) : (
      <>
        LocalReel's speech service stopped, so voice-overs can't be recorded or checked. {reopen}
        {logHint(logs, "speech.log")}
      </>
    );
  return null;
}
