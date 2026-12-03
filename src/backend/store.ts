import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { PROJECTS_DIR, projectDir } from "./paths.js";
import { Brief, Project, Theme, type Aspect } from "./model.js";
import { emit } from "./events.js";
import { BLOCK_MAP } from "./catalog/blocks.js";

export const newId = (n = 8) => crypto.randomBytes(n).toString("base64url").replace(/[-_]/g, "x").slice(0, n);

export function listProjects(): Project[] {
  return fs
    .readdirSync(PROJECTS_DIR, { withFileTypes: true })
    .filter((d) => d.isDirectory() && fs.existsSync(path.join(PROJECTS_DIR, d.name, "project.json")))
    .map((d) => getProject(d.name))
    .filter((p): p is Project => !!p)
    .sort((a, b) => b.updatedAt - a.updatedAt);
}

export function getProject(id: string): Project | null {
  if (!/^[a-zA-Z0-9]+$/.test(id)) return null;
  const f = path.join(projectDir(id), "project.json");
  if (!fs.existsSync(f)) return null;
  return retireBlocks(Project.parse(JSON.parse(fs.readFileSync(f, "utf8"))));
}

/** A scene whose template was removed from the catalog shows its beat as a statement (saved on the next edit). */
function retireBlocks(p: Project): Project {
  for (const s of p.scenes) {
    if (BLOCK_MAP.has(s.block)) continue;
    let text = s.message.trim() || p.brief.product;
    if (text.length > 90) text = text.slice(0, text.lastIndexOf(" ", 89) > 40 ? text.lastIndexOf(" ", 89) : 89).replace(/[,;:]$/, "");
    const longest = text.split(/\s+/).sort((a, b) => b.length - a.length)[0].replace(/[.,!?;:]+$/, "").slice(0, 30);
    s.block = "statement";
    s.props = { text, emphasis: longest };
  }
  return p;
}

export function mustGetProject(id: string): Project {
  const p = getProject(id);
  if (!p) throw Object.assign(new Error(`Project ${id} not found`), { statusCode: 404 });
  return p;
}

export function saveProject(p: Project): Project {
  p.updatedAt = Date.now();
  const dir = projectDir(p.id);
  fs.mkdirSync(dir, { recursive: true });
  const tmp = path.join(dir, "project.json.tmp");
  fs.writeFileSync(tmp, JSON.stringify(p, null, 2));
  fs.renameSync(tmp, path.join(dir, "project.json"));
  emit({ kind: "project", topic: "project", message: "updated", projectId: p.id });
  return p;
}

export function createProject(input: { name?: string; brief: unknown; theme?: unknown; aspect?: Aspect }): Project {
  const brief = Brief.parse(input.brief);
  const id = newId();
  const p = Project.parse({
    id,
    name: input.name || brief.product,
    createdAt: Date.now(),
    updatedAt: Date.now(),
    aspect: input.aspect ?? "16:9",
    brief,
    theme: Theme.parse(input.theme ?? {}),
  });
  for (const sub of ["assets", "audio", "preview", "renders"]) fs.mkdirSync(path.join(projectDir(id), sub), { recursive: true });
  return saveProject(p);
}

export function deleteProject(id: string) {
  const p = mustGetProject(id);
  fs.rmSync(projectDir(p.id), { recursive: true, force: true });
}

/** Serialize mutations per project so concurrent jobs can't clobber each other. */
const locks = new Map<string, Promise<unknown>>();
export async function withProject<T>(id: string, fn: (p: Project) => Promise<T> | T): Promise<T> {
  const prev = locks.get(id) ?? Promise.resolve();
  let release!: () => void;
  const next = new Promise<void>((r) => (release = r));
  locks.set(id, prev.then(() => next));
  await prev.catch(() => {});
  try {
    return await fn(mustGetProject(id));
  } finally {
    release();
  }
}
