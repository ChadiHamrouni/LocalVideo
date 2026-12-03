// Builds LocalReel's icon set from a Lucide release (https://lucide.dev, ISC license; some icons from Feather, MIT).
//   npm pack lucide-static@<version>   then extract package/icon-nodes.json, package/tags.json, package/LICENSE
//   node scripts/build-icons.mjs <extracted package dir>
// Writes the drawing for Node (src/backend/catalog/icon-set.json: name -> inner SVG, 24x24, stroke-based), the words
// for the models (sidecar/ai/prompts/icon-tags.json: name -> what it shows) and the license next to the drawings.
import fs from "node:fs";
import path from "node:path";

const [src, repo] = process.argv.slice(2);
if (!src || !repo) throw new Error("usage: node scripts/build-icons.mjs <lucide-static package dir> <lucide source dir (icons/*.json)>");
// Categories (food-beverage, sports, layout, arrows...) come from the source's per-icon metadata; "$extends:x" inherits x's.
const meta = (name) => {
  const f = path.join(repo, "icons", `${name}.json`);
  return fs.existsSync(f) ? JSON.parse(fs.readFileSync(f, "utf8")) : {};
};
const categoriesOf = (name, seen = new Set()) => {
  if (seen.has(name)) return [];
  seen.add(name);
  return [...new Set((meta(name).categories ?? []).flatMap((c) => (c.startsWith("$extends:") ? categoriesOf(c.slice(9), seen) : [c])))];
};
const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/(\w:)/, "$1")), "..");
const nodes = JSON.parse(fs.readFileSync(path.join(src, "icon-nodes.json"), "utf8"));
const tags = JSON.parse(fs.readFileSync(path.join(src, "tags.json"), "utf8"));
const version = JSON.parse(fs.readFileSync(path.join(src, "package.json"), "utf8")).version;

const attr = (v) => String(v).replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");
const draw = {};
const words = {};
const categories = {};
for (const name of Object.keys(nodes).sort()) {
  // pathLength=1 on every shape lets a renderer draw the icon on with one stroke-dashoffset animation.
  draw[name] = nodes[name]
    .map(([tag, a]) => `<${tag} ${Object.entries(a).filter(([k]) => k !== "key").map(([k, v]) => `${k}="${attr(v)}"`).join(" ")} pathLength="1"/>`)
    .join("");
  words[name] = [name.replace(/-/g, " "), ...(tags[name] ?? [])].join(", ");
  categories[name] = categoriesOf(name);
}
fs.writeFileSync(path.join(ROOT, "src/backend/catalog/icon-set.json"), JSON.stringify({ version, icons: draw }));
fs.writeFileSync(path.join(ROOT, "sidecar/ai/prompts/icon-tags.json"), JSON.stringify({ version, icons: words, categories }, null, 0).replace(/(",|\],)"/g, '$1\n"'));
fs.copyFileSync(path.join(src, "LICENSE"), path.join(ROOT, "src/backend/catalog/icon-set.LICENSE"));
console.log(`lucide ${version}: ${Object.keys(draw).length} icons`);
