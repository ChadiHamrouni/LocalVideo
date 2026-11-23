import type { Project, Scene } from "../backend/model";
import type { Settings } from "../backend/settings";

export type { Project, Scene, Settings };

async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body === undefined ? undefined : { "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const json = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((json as any).error ?? `${res.status} ${res.statusText}`);
  return json as T;
}

export interface OllamaModel {
  name: string;
  sizeGB: number;
  parameterSize?: string;
  quantization?: string;
  capabilities: string[];
}

export interface CatalogBlock {
  id: string;
  name: string;
  description: string;
  purposes: string[];
}

export const api = {
  health: () => req<any>("GET", "/api/health"),
  settings: () => req<{ settings: Settings; roles: Array<{ id: string; label: string; help: string; needs: string[] }> }>("GET", "/api/settings"),
  saveSettings: (patch: unknown) => req<{ settings: Settings }>("PUT", "/api/settings", patch),
  models: () => req<{ ollama: OllamaModel[]; speech: any }>("GET", "/api/models"),
  testRole: (role: string) => req<{ ms: number; output: unknown; model: string }>("POST", "/api/models/test", { role }),
  catalog: () => req<CatalogBlock[]>("GET", "/api/catalog"),

  projects: () => req<Project[]>("GET", "/api/projects"),
  project: (id: string) => req<{ project: Project; job: string | null }>("GET", `/api/projects/${id}`),
  createProject: (body: unknown) => req<Project>("POST", "/api/projects", body),
  updateProject: (id: string, body: unknown) => req<Project>("PATCH", `/api/projects/${id}`, body),
  deleteProject: (id: string) => req("DELETE", `/api/projects/${id}`),
  cancel: (id: string) => req("POST", `/api/projects/${id}/cancel`),

  uploadAsset: (id: string, name: string, dataBase64: string) => req<Project>("POST", `/api/projects/${id}/assets`, { name, dataBase64 }),
  deleteAsset: (id: string, assetId: string) => req<Project>("DELETE", `/api/projects/${id}/assets/${assetId}`),

  storyboard: (id: string) => req("POST", `/api/projects/${id}/storyboard`),
  voice: (id: string) => req("POST", `/api/projects/${id}/voice`),
  review: (id: string, vision = true) => req("POST", `/api/projects/${id}/review`, { vision }),
  render: (id: string, quality?: string) => req("POST", `/api/projects/${id}/render`, { quality }),

  chat: (id: string, message: string) => req("POST", `/api/projects/${id}/chat`, { message }),
  clearChat: (id: string) => req<Project>("DELETE", `/api/projects/${id}/chat`),
  editScene: (id: string, sceneId: string, instruction: string) => req("POST", `/api/projects/${id}/scenes/${sceneId}/edit`, { instruction }),
  regenerateScene: (id: string, sceneId: string, block?: string) => req("POST", `/api/projects/${id}/scenes/${sceneId}/regenerate`, { block }),
  autofixScene: (id: string, sceneId: string) => req("POST", `/api/projects/${id}/scenes/${sceneId}/autofix`),
  patchScene: (id: string, sceneId: string, body: unknown) => req<Project>("PATCH", `/api/projects/${id}/scenes/${sceneId}`, body),
  deleteScene: (id: string, sceneId: string) => req<Project>("DELETE", `/api/projects/${id}/scenes/${sceneId}`),
  reorder: (id: string, order: string[]) => req<Project>("POST", `/api/projects/${id}/scenes/reorder`, { order }),
};

export interface AppEvent {
  ts: number;
  kind: "log" | "progress" | "project";
  topic: string;
  message: string;
  level?: "info" | "warn" | "error";
  projectId?: string;
  progress?: number;
}

export function subscribe(fn: (e: AppEvent) => void) {
  const es = new EventSource("/api/events");
  es.onmessage = (m) => fn(JSON.parse(m.data));
  return () => es.close();
}

export const fileToBase64 = (f: File) =>
  new Promise<string>((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = reject;
    r.readAsDataURL(f);
  });
