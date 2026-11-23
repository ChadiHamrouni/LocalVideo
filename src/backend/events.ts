import { EventEmitter } from "node:events";

export type LogLevel = "info" | "warn" | "error";

export interface AppEvent {
  ts: number;
  kind: "log" | "progress" | "project";
  topic: string;
  message: string;
  level?: LogLevel;
  projectId?: string;
  progress?: number;
}

/** In-process event bus; the server streams it to the UI over SSE. */
export const bus = new EventEmitter();
bus.setMaxListeners(50);

const recent: AppEvent[] = [];

export function emit(ev: Omit<AppEvent, "ts">) {
  const full = { ts: Date.now(), ...ev };
  recent.push(full);
  if (recent.length > 300) recent.shift();
  bus.emit("event", full);
  const prefix = `[${ev.topic}]`;
  if (ev.kind === "log") (ev.level === "error" ? console.error : ev.level === "warn" ? console.warn : console.log)(prefix, ev.message);
}

export function log(topic: string, message: string, level: LogLevel = "info", projectId?: string) {
  emit({ kind: "log", topic, message, level, projectId });
}

export function progress(projectId: string, topic: string, message: string, progress: number) {
  emit({ kind: "progress", topic, message, projectId, progress });
}

export function recentEvents() {
  return recent.slice(-100);
}
