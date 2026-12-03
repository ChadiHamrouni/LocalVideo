import { z } from "zod";
import type { BlockDef, RenderCtx, Rendered } from "./blocks.js";
import { localGsap, registry, TOKEN_VARS, valueProblems } from "./registry.js";

// Local copies (type-only import from blocks.ts: it imports this file, so no runtime cycle).
const esc = (s: unknown) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const defineBlock = <S extends z.ZodTypeAny>(b: BlockDef<S>) => b as unknown as BlockDef;

/**
 * Data blocks: the model supplies data (chart values, a library item's values); code does all the drawing,
 * so a small model can't produce overlaps or cut-off labels. Everything is CSS @keyframes (frame-exact under
 * HyperFrames' seeking) in the theme's colors.
 */

const f2 = (n: number) => n.toFixed(2);
const px = (n: number) => `${Math.round(n)}px`;

// ---------------------------------------------------------------- chart
const chart = defineBlock({
  id: "chart",
  name: "Chart",
  numbers: true,
  still: true,
  schema: z.object({
    kind: z.enum(["bar", "line"]),
    title: z.string().max(60),
    labels: z.array(z.string().min(1).max(18)).min(2).max(8),
    values: z.array(z.number().min(0).max(1e9)).min(2).max(8),
    unit: z.string().max(6),
    highlight: z.number().int().min(-1).max(7),
  }),
  minDuration: (p) => 2.4 + p.values.length * 0.2,
  validate: (p) => (p.labels.length !== p.values.length ? ["labels and values must have the same length"] : []),
  render: (p, c): Rendered => {
    const n = Math.min(p.labels.length, p.values.length);
    const vals: number[] = p.values.slice(0, n);
    const top = Math.max(...vals, 1e-9);
    // Sized from the visible safe area (a cinematic letterbox takes a quarter of the height): the plot gets what's
    // left after the title, the values above it and the labels under it.
    const W = Math.min(c.width * (c.portrait ? 0.82 : 0.7), c.safe.width * 0.92);
    const around = (p.title ? 170 : 0) + 56 + (p.kind === "bar" ? 140 + 110 : 90 + 100 + 60);
    const H = Math.max(c.safe.height * 0.25, Math.min(c.height * (c.portrait ? 0.42 : 0.5), c.safe.height - around));
    const grow = 0.6;
    const ints = vals.every((v) => Number.isInteger(v));
    const counter = (k: number, v: number, at: number) => {
      const prop = `--ch-${c.sceneId}-${k}`.replace(/[^a-zA-Z0-9_-]/g, "");
      return {
        html: ints
          ? `<span class="ch-num" style="min-width:${String(Math.round(v)).length}ch;animation:ch${prop.slice(2)} 1.2s cubic-bezier(.16,1,.3,1) ${f2(at)}s both;counter-reset:n var(${prop})"></span>`
          : `<span class="ch-fade" style="animation-delay:${f2(at + 0.8)}s">${esc(v)}</span>`,
        css: ints ? `@property ${prop}{syntax:'<integer>';inherits:false;initial-value:0}@keyframes ch${prop.slice(2)}{from{${prop}:0}to{${prop}:${Math.round(v)}}}` : "",
      };
    };
    let body = "";
    let css = "";
    if (p.kind === "bar") {
      const bw = Math.min(180, (W / n) * 0.58);
      const cells = vals.map((v, k) => {
        const at = grow + k * 0.18;
        const cnt = counter(k, v, at);
        css += cnt.css;
        const h = Math.max(6, (H * v) / top);
        // Equal slots; each value and label fits its slot, and all values (all labels) share one size.
        return `<div class="ch-col${k === p.highlight ? " hl" : ""}">
          <div class="ch-val" data-fit-group="ch-val" style="animation-delay:${f2(at)}s">${cnt.html}<span class="ch-u">${esc(p.unit)}</span></div>
          <div class="ch-bar" style="width:${px(bw)};height:${px(h)};animation-delay:${f2(at)}s"></div>
          <div class="ch-lab" data-fit-group="ch-lab">${esc(p.labels[k])}</div></div>`;
      });
      body = `<div class="ch-bars" style="width:${px(W)};height:${px(H + 140)}">${cells.join("")}</div>`;
      css += `.ch-bars{display:flex;align-items:flex-end;justify-content:space-around;border-bottom:3px solid color-mix(in srgb,var(--text) 25%,transparent);padding-bottom:0}
        .ch-col{flex:1 1 0;min-width:0;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;height:100%;position:relative}
        .ch-bar{border-radius:14px 14px 0 0;background:linear-gradient(180deg,var(--accent),var(--primary));transform-origin:50% 100%;animation:ch-grow 1.2s cubic-bezier(.16,1,.3,1) both;box-shadow:0 0 60px -20px var(--primary)}
        .ch-col.hl .ch-bar{background:linear-gradient(180deg,#fff,var(--accent));box-shadow:0 0 80px -10px var(--accent)}
        @keyframes ch-grow{from{transform:scaleY(0)}to{transform:scaleY(1)}}
        .ch-val{align-self:stretch;text-align:center;white-space:nowrap;font-size:${c.portrait ? 48 : 56}px;font-weight:750;margin-bottom:14px;font-variant-numeric:tabular-nums;animation:lr-rise .6s var(--ease) both}
        .ch-num{display:inline-block;text-align:center}
        .ch-lab{position:absolute;left:0;right:0;top:calc(100% + 18px);text-align:center;text-wrap:balance;font-size:${c.portrait ? 30 : 34}px;line-height:1.15;color:var(--muted)}`;
    } else {
      const step = W / (n - 1);
      const slot = Math.min(step, c.width * 0.24);
      const pts = vals.map((v, k) => [k * step, H - (H * v) / top] as const);
      const d = pts.map(([x, y], k) => `${k ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
      const len = pts.slice(1).reduce((a, [x, y], k) => a + Math.hypot(x - pts[k][0], y - pts[k][1]), 0);
      const draw = 1.8;
      const dots = pts
        .map(([x, y], k) => {
          const at = grow + (draw * k) / (n - 1);
          const cnt = counter(k, vals[k], at);
          css += cnt.css;
          // A slot per point (no wider than the gap to the next one, nor past the frame margin beside the chart).
          return `<div class="ch-pt${k === p.highlight ? " hl" : ""}" style="left:${px(x)};top:${px(y)};animation-delay:${f2(at)}s"><div class="ch-pv" data-fit-group="ch-val" style="width:${px(slot)}">${cnt.html}<span class="ch-u">${esc(p.unit)}</span></div></div>
            <div class="ch-xl" data-fit-group="ch-lab" style="left:${px(x)};top:${px(H + 26)};width:${px(slot)}">${esc(p.labels[k])}</div>`;
        })
        .join("");
      body = `<div class="ch-line" style="width:${px(W)};height:${px(H)}">
        <svg width="${Math.round(W)}" height="${Math.round(H)}" viewBox="0 0 ${Math.round(W)} ${Math.round(H)}" style="overflow:visible"><path d="${d}" class="ch-path" style="stroke-dasharray:${len.toFixed(0)};stroke-dashoffset:${len.toFixed(0)};animation:ch-draw ${draw}s ease-in-out ${grow}s forwards"/></svg>${dots}</div>`;
      css += `.ch-line{position:relative;margin-bottom:60px;border-left:3px solid color-mix(in srgb,var(--text) 20%,transparent);border-bottom:3px solid color-mix(in srgb,var(--text) 20%,transparent)}
        .ch-path{fill:none;stroke:var(--accent);stroke-width:8;stroke-linecap:round;stroke-linejoin:round;filter:drop-shadow(0 0 12px color-mix(in srgb,var(--accent) 60%,transparent))}
        @keyframes ch-draw{to{stroke-dashoffset:0}}
        .ch-pt{position:absolute;width:26px;height:26px;margin:-13px 0 0 -13px;border-radius:50%;background:var(--text);border:5px solid var(--primary);animation:ch-pop .5s cubic-bezier(.2,1.4,.4,1) both}
        .ch-pt.hl{background:var(--accent)}
        @keyframes ch-pop{from{transform:scale(0)}to{transform:scale(1)}}
        .ch-pv{position:absolute;bottom:40px;left:50%;transform:translateX(-50%);text-align:center;font-size:44px;font-weight:750;white-space:nowrap}
        .ch-num{display:inline-block;text-align:center}
        .ch-xl{position:absolute;transform:translateX(-50%);text-align:center;text-wrap:balance;line-height:1.15;font-size:30px;color:var(--muted)}`;
    }
    return {
      html: `<div class="ch-wrap">${p.title ? `<h2 class="lr-h2 lr-in ch-title" style="--d:.1s">${esc(p.title)}</h2>` : ""}${body}</div>`,
      css: `${css}
        .ch-wrap{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:56px;width:100%;height:100%}
        .ch-num::after{content:counter(n)}
        .ch-u{font-size:.6em;color:var(--accent-ink);margin-left:.08em}
        .ch-fade{animation:lr-xin .4s ease both}`,
    };
  },
});

// ---------------------------------------------------------------- html (experiment: model-written HTML/CSS)
const FORBIDDEN: Array<[RegExp, string]> = [
  [/<\s*(!doctype|html|head|body|meta|title)\b/i, "write only the scene's own elements: no <!DOCTYPE>, <html>, <head>, <meta>, <title> or <body> (the engine provides the page)"],
  [/<\s*script/i, "no <script>: animate with CSS @keyframes only"],
  [/<\s*(iframe|object|embed|link|meta|base|form|input|textarea|button|video|audio|img|style)\b/i, "only plain HTML elements and inline <svg> (no iframe, img, video, link, style tags)"],
  [/\son[a-z]+\s*=/i, "no event handler attributes (onclick=...)"],
  [/javascript:/i, "no javascript: URLs"],
  [/\b(src|href|xlink:href)\s*=\s*["']?(?!#)/i, "no src/href to files or websites (only #id references inside the SVG)"],
  [/url\(\s*["']?(?!#|data:image\/svg\+xml)/i, "no url(...) to files or websites"],
  [/@import|expression\s*\(|position\s*:\s*fixed/i, "no @import, expression() or position:fixed"],
];

/**
 * Problems with model-written HTML/CSS (empty = allowed). Rejected, never silently fixed, so the model learns; each
 * names where and what it found ("in html: `<style>`"), since a rule alone doesn't tell a model which line broke it.
 */
export function htmlProblems(html: string, css: string): string[] {
  const out: string[] = [];
  for (const [rx, why] of FORBIDDEN) {
    for (const [field, text] of [["html", html], ["css", css]] as const) {
      const m = text.match(rx);
      if (!m) continue;
      const at = m.index ?? 0;
      const snippet = text.slice(Math.max(0, at - 20), at + 40).replace(/\s+/g, " ").trim();
      out.push(`${why}; found in ${field}: "${snippet}"${/<\s*style/i.test(m[0]) ? " (CSS goes in the css field, not a <style> tag)" : ""}`);
    }
  }
  if (!/@keyframes/.test(css) && !/animation/.test(html)) out.push("add motion: at least one CSS @keyframes animation");
  return [...new Set(out)];
}

/** Keyframe names made unique per scene (scenes share one document in the preview). */
function scopeKeyframes(html: string, css: string, sid: string): { html: string; css: string } {
  const names = [...css.matchAll(/@keyframes\s+([A-Za-z_][\w-]*)/g)].map((m) => m[1]);
  if (!names.length) return { html, css };
  const rx = new RegExp(`(?<![\\w-])(${names.map((n) => n.replace(/[-]/g, "\\-")).join("|")})(?![\\w-])`, "g");
  const inDecl = (s: string) => s.replace(/(animation(?:-name)?\s*:\s*)([^;}"]+)/g, (_m, a: string, v: string) => a + v.replace(rx, `$1-${sid}`));
  return {
    css: inDecl(css).replace(/@keyframes\s+([A-Za-z_][\w-]*)/g, (_m, n: string) => `@keyframes ${n}-${sid}`),
    html: html.replace(/style\s*=\s*"([^"]*)"/g, (_m, st: string) => `style="${inDecl(st)}"`),
  };
}

const html = defineBlock({
  id: "html",
  name: "Custom HTML (experiment)",
  still: true,
  internal: true,
  schema: z.object({
    html: z.string().min(1).max(16000),
    css: z.string().max(16000),
  }),
  minDuration: () => 2,
  validate: (p) => htmlProblems(p.html, p.css),
  render: (p, c): Rendered => {
    const sid = c.sceneId.replace(/[^a-zA-Z0-9_-]/g, "");
    const scoped = scopeKeyframes(p.html, p.css, sid);
    // The model draws on the full frame (it is told 1920x1080), not the padded content area.
    return { html: `<div class="hx" style="position:absolute;left:50%;top:50%;width:${c.width}px;height:${c.height}px;transform:translate(-50%,-50%);overflow:hidden">${scoped.html}</div>`, css: scoped.css };
  },
});

// ---------------------------------------------------------------- HyperFrames registry item
/** Theme colors for color variables the model left unset, matched by the variable's name. */
function themeColor(id: string, t: RenderCtx["theme"]): string | null {
  const k = id.toLowerCase();
  if (/accent|highlight|pop/.test(k)) return t.accent;
  if (/primary|brand|main|fill/.test(k)) return t.primary;
  if (/^bg$|background|backdrop|canvas/.test(k)) return t.background;
  if (/surface|card|panel/.test(k)) return t.surface;
  if (/text|ink|fg|foreground|label|title/.test(k)) return t.text;
  if (/muted|secondary|subtle/.test(k)) return t.muted;
  return null;
}

const libraryItem = defineBlock({
  id: "hf",
  name: "Animation (library)",
  internal: true, // offered through find/add tools (too many items for the template list)
  still: true, // items run their own camera
  schema: z.object({
    item: z.string().min(1),
    values: z.record(z.string(), z.any()).default({}),
  }),
  minDuration: (p) => Math.min(6, Math.max(1.5, (registry().get(p.item)?.duration ?? 3) * 0.5)),
  validate: (p) => {
    const it = registry().get(p.item);
    if (!it) return [`no animation named "${p.item}"`];
    if (it.blocked) return [`${p.item} can't be used here (${it.blocked})`];
    return valueProblems(it, p.values ?? {});
  },
  render: (p, c): Rendered => {
    const it = registry().get(p.item);
    if (!it || !c.include) return { html: `<div class="hfm-missing">${esc(p.item)}</div>`, css: ".hfm-missing{color:var(--muted)}" };
    const url = c.include(it.file);
    for (const d of it.deps) c.include(d);
    // ~20 items call the page's GSAP without loading it (they expect a host that has it). A scene exported on its own
    // has none, the item's script throws and the render stalls, so the page loads the registry's local GSAP first.
    const gsapFile = localGsap();
    const gsap = gsapFile ? `<script src="${esc(c.include(gsapFile))}"></script>` : "";
    const values: Record<string, unknown> = { ...(p.values ?? {}) };
    for (const k of Object.keys(values)) if (TOKEN_VARS.has(k)) delete values[k]; // the theme owns these
    const itemDir = url.slice(0, url.lastIndexOf("/"));
    for (const v of it.vars) {
      if (TOKEN_VARS.has(v.id)) continue;
      if (values[v.id] === undefined && v.type === "color") {
        const t = themeColor(v.id, c.theme);
        if (t) values[v.id] = t;
      }
      // Image variables can take a project asset id: point at the asset from the item's own folder.
      if (v.type === "image" && typeof values[v.id] === "string" && /^asset_/.test(values[v.id] as string)) {
        const a = c.assetUrl(values[v.id] as string);
        if (a) values[v.id] = /^(\/|https?:)/.test(a) ? a : relPosix(itemDir, a);
      }
    }
    const json = JSON.stringify(values).replace(/'/g, "&#39;");
    // HyperFrames design tokens from the theme, on the mount itself (nearest to the item): items map their
    // accent choices to them (green -> --brand, blue -> --accent, violet -> --accent-2).
    const t = c.theme;
    const tokens = [
      `--fg:${t.text}`, `--brand:${t.primary}`, `--accent:${t.accent}`, `--accent-2:color-mix(in srgb,${t.primary} 50%,${t.accent})`,
      `--surface:${t.surface}`, `--muted:${t.muted}`, `--bg:${t.background}`,
      // Items tune their own (tight) tracking for regular-width faces: condensed look fonts would collide (compose.ts).
      `--font-display:var(--display-lib,${t.font})`, `--font-body:${t.font}`,
    ].join(";");
    return {
      html: `${gsap}<div class="hfm"${it.kind === "component" ? " data-clear-bg" : ""} style="width:${c.width}px;height:${c.height}px">
        <div data-composition-id="${esc(it.compId)}" data-composition-src="${esc(url)}" data-variable-values='${json}' data-start="${c.start.toFixed(3)}" data-duration="${c.duration.toFixed(3)}" data-width="${c.width}" data-height="${c.height}" style="position:absolute;inset:0;${tokens}"></div></div>`,
      css: `.hfm{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);overflow:hidden}`,
    };
  },
});

/** posix relative path from a folder to a file, both relative to the same root. */
function relPosix(fromDir: string, to: string): string {
  const a = fromDir.split("/").filter(Boolean);
  const b = to.split("/").filter(Boolean);
  let i = 0;
  while (i < a.length && i < b.length && a[i] === b[i]) i++;
  return [...a.slice(i).map(() => ".."), ...b.slice(i)].join("/");
}

export const EXPLAIN_BLOCKS: BlockDef[] = [chart, html, libraryItem];
