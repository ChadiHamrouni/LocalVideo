import { z } from "zod";
import type { Purpose, Theme } from "../model.js";
import { ICON_NAMES, iconSvg } from "./icons.js";
import { SHOT_BLOCKS } from "./shots.js";

/**
 * The scene catalog. Small models never write animation code: they pick a block
 * and fill its typed props. Design quality lives here, in hand-tuned HTML/CSS.
 *
 * All motion is plain CSS @keyframes. HyperFrames seeks CSS animations relative to
 * the nearest [data-start] ancestor, so a scene renders identically standalone or
 * inside the full film, which is what makes per-scene render caching possible.
 */

export interface RenderCtx {
  sceneId: string;
  /** Absolute start of the scene in its composition (timed media needs absolute data-start). */
  start: number;
  width: number;
  height: number;
  duration: number;
  theme: Theme;
  portrait: boolean;
  /** Resolve an asset id to a URL usable from the composition file, or null. */
  assetUrl: (id: string) => string | null;
  /** Credit line for a web asset ("Photo: ... by ..., CC BY 2.0"), or "" for the user's own media. */
  assetCredit: (id: string) => string;
  /** Pixel size of an image asset when known (photos from the web are often only ~1000 px wide). */
  assetSize: (id: string) => { width: number; height: number } | null;
  isLast: boolean;
  /** Narration words with times in scene seconds (from the STT listen-back), for voice-synced animation. */
  speech: Array<{ word: string; start: number; end: number }>;
  /** When the narration ends, in scene seconds (0 if none). */
  spokenUntil: number;
  /** Length of the transition into the next scene (it overlaps this scene's last seconds); 0 for a cut or the end. */
  outSec?: number;
}

// ---------- voice sync ----------
const STOP = new Set(["the", "and", "for", "with", "your", "you", "that", "this", "its", "it's", "from", "into", "every", "each", "a", "an", "to", "of", "on", "in", "by", "or", "is", "are", "can", "what"]);
const norm = (w: string) => w.toLowerCase().replace(/[^a-z0-9]/g, "");
const stem = (w: string) => norm(w).slice(0, 5);

/**
 * When does the voice-over talk about each item? Finds the first spoken word matching one of the
 * item's keywords (in order, so items are matched left to right). Items never mentioned get times
 * spread over the narration, so every item still gets its moment.
 */
export function cueTimes(items: string[], c: RenderCtx, fallbackStart = 0.9): number[] {
  const words = c.speech;
  const end = c.spokenUntil > 0 ? c.spokenUntil : c.duration - 0.8;
  const span = Math.max(0.6, end - fallbackStart);
  const out: number[] = [];
  let from = 0;
  items.forEach((text, i) => {
    const keys = text.split(/\s+/).map(stem).filter((k) => k.length >= 3 && !STOP.has(k));
    const hit = words.findIndex((w, j) => {
      const s = stem(w.word);
      return j >= from && s.length >= 3 && !STOP.has(s) && keys.some((k) => s.startsWith(k) || k.startsWith(s));
    });
    if (hit >= 0) {
      from = hit + 1;
      out.push(Math.max(0.3, words[hit].start - 0.12));
    } else out.push(fallbackStart + (span * (i + 0.15)) / items.length);
  });
  // Keep cues ordered and at least 0.5 s apart so each highlight reads.
  for (let i = 1; i < out.length; i++) out[i] = Math.max(out[i], out[i - 1] + 0.5);
  return out;
}

/**
 * Word-level alignment of on-screen text to the narration: when is each on-screen word spoken?
 * Greedy in-order match with a small look-ahead; unspoken words inherit the previous word's time.
 * Without narration it falls back to a simple stagger (`start` + i * `step`).
 */
export function spokenTimes(textWords: string[], c: RenderCtx, start: number, step: number): number[] {
  const sp = c.speech;
  if (!sp.length) return textWords.map((_, i) => start + i * step);
  const out: number[] = [];
  let j = 0;
  let prev = Math.max(0.2, sp[0].start - 0.1);
  for (const w of textWords) {
    const s = stem(w);
    let hit = -1;
    for (let k = j; k < Math.min(sp.length, j + 6); k++) {
      const t = stem(sp[k].word);
      if (s && t && (t.startsWith(s) || s.startsWith(t))) {
        hit = k;
        break;
      }
    }
    if (hit >= 0) {
      prev = sp[hit].start;
      j = hit + 1;
    }
    out.push(prev);
  }
  return out;
}

export interface Rendered {
  html: string;
  css: string;
}

export interface BlockDef<S extends z.ZodTypeAny = z.ZodTypeAny> {
  id: string;
  name: string;
  /** One line shown to the router model. Keep it short and concrete. */
  description: string;
  purposes: Purpose[];
  schema: S;
  /** Seconds the animation needs to read comfortably. */
  minDuration: (props: z.infer<S>) => number;
  render: (props: z.infer<S>, ctx: RenderCtx) => Rendered;
  /** Deterministic fix-ups for common small-model slips. */
  repair?: (props: z.infer<S>) => z.infer<S>;
  validate?: (props: z.infer<S>) => string[];
  example: { message: string; props: z.infer<S>; narration: string };
}

/** Generic identity helper so each block keeps its schema-inferred prop types. */
export function defineBlock<S extends z.ZodTypeAny>(b: BlockDef<S>): BlockDef {
  return b as unknown as BlockDef;
}

// ---------- helpers ----------
export const esc = (s: unknown) =>
  String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
const d = (s: number) => `--d:${s.toFixed(2)}s`;
const words = (s: string) => s.trim().split(/\s+/).filter(Boolean);
const short = (max: number, what: string) => z.string().min(1).max(max).describe(`${what} (max ${max} chars)`);

// ---------- blocks ----------

const kineticTitle = defineBlock({
  id: "kinetic-title",
  name: "Kinetic title",
  description: "Huge headline that builds word by word, with optional small label above and subline below.",
  purposes: ["hook", "reveal"],
  schema: z.object({
    eyebrow: z.string().max(28).describe("tiny uppercase label above the headline, may be empty"),
    headline: short(56, "punchy headline, max 7 words"),
    subline: z.string().max(90).describe("one supporting sentence, may be empty"),
  }),
  minDuration: (p) => 1.6 + words(p.headline).length * 0.12 + (p.subline ? 1.2 : 0),
  validate: (p) => (words(p.headline).length > 7 ? ["headline must be 7 words or fewer"] : []),
  render: (p, c) => {
    const ws = words(p.headline);
    const last = ws.length - 1;
    // Each headline word rises in as the voice says it (falls back to a stagger with no narration).
    const lit = spokenTimes(ws, c, 0.25, 0.09);
    const hw = ws
      .map((w, i) => `<span class="kt-w${i === last ? " lr-grad" : ""}" style="${d(Math.max(0.2, lit[i] - 0.15))}">${esc(w)}</span>`)
      .join(" ");
    const after = Math.max(...lit) + 0.2;
    return {
      html: `<div class="lr-col lr-center">
        ${p.eyebrow ? `<div class="lr-eyebrow lr-in" style="${d(0.1)}">${esc(p.eyebrow)}</div>` : ""}
        <h1 class="kt-h">${hw}</h1>
        ${p.subline ? `<p class="lr-sub lr-in" style="${d(after + 0.25)}">${esc(p.subline)}</p>` : ""}
      </div>`,
      css: `.kt-h{font-size:${c.portrait ? 104 : 128}px;line-height:1.02;letter-spacing:-.035em;font-weight:800;margin:0;max-width:88%;text-wrap:balance}
        .kt-w{display:inline-block;animation:lr-rise .8s var(--ease) both;animation-delay:var(--d)}`,
    };
  },
  example: {
    message: "Introduce LocalReel as a launch-video studio that runs locally",
    props: { eyebrow: "Introducing LocalReel", headline: "Launch videos, made locally", subline: "Small local models write, voice and render your video." },
    narration: "Meet LocalReel. Launch videos, written, voiced and rendered on your own machine.",
  },
});

const statement = defineBlock({
  id: "statement",
  name: "Big statement",
  description: "One bold sentence with one key phrase highlighted. Good for a problem, a claim or a turning point.",
  purposes: ["hook", "problem", "proof", "reveal"],
  schema: z.object({
    text: short(90, "one bold sentence"),
    emphasis: short(30, "exact phrase copied from text to highlight"),
  }),
  minDuration: (p) => 2.2 + words(p.text).length * 0.15,
  repair: (p) => {
    if (p.text.toLowerCase().includes(p.emphasis.toLowerCase())) return p;
    const longest = words(p.text).sort((a, b) => b.length - a.length)[0] ?? p.text;
    return { ...p, emphasis: longest.replace(/[.,!?;:]+$/, "") };
  },
  render: (p, c) => {
    // Karaoke read-along: the sentence appears dim and each word lights up as it is spoken;
    // the emphasis phrase turns accent-colored and gets an underline that sweeps in word by word.
    const ws = words(p.text);
    const lit = spokenTimes(ws, c, 0.6, 0.16);
    const emStart = p.text.toLowerCase().indexOf(p.emphasis.toLowerCase());
    let pos = 0;
    const spans = ws.map((w, i) => {
      const at = p.text.indexOf(w, pos);
      pos = at + w.length;
      const em = emStart >= 0 && at >= emStart && at < emStart + p.emphasis.length;
      return `<span class="st-w${em ? " st-em" : ""}" style="--t:${lit[i].toFixed(2)}s">${esc(w)}</span>`;
    });
    return {
      html: `<div class="lr-col lr-center"><p class="st-t lr-in" style="${d(0.15)}">${spans.join(" ")}</p></div>`,
      css: `.st-t{font-size:${c.portrait ? 84 : 100}px;line-height:1.14;font-weight:750;letter-spacing:-.028em;max-width:${c.portrait ? 90 : 80}%;margin:0;text-wrap:balance}
        .st-w{color:rgba(255,255,255,.26);animation:st-lit .35s ease-out var(--t) forwards}
        @keyframes st-lit{to{color:var(--text)}}
        .st-em{animation:st-lit-em .35s ease-out var(--t) forwards;background:linear-gradient(90deg,var(--primary),var(--accent)) no-repeat 0 92%/0% .09em;padding-bottom:.04em}
        @keyframes st-lit-em{to{color:var(--accent);background-size:100% .09em}}`,
    };
  },
  example: {
    message: "Making a launch video by hand takes a lot of editing time",
    props: { text: "Your product is ready. The launch video isn't.", emphasis: "The launch video" },
    narration: "Your product is ready. The launch video? Not yet.",
  },
});

const featureGrid = defineBlock({
  id: "feature-grid",
  name: "Feature grid",
  description: "Title plus 2-4 cards, each with a line icon, short label and one-line detail.",
  purposes: ["feature", "reveal"],
  schema: z.object({
    title: short(48, "section title"),
    features: z
      .array(
        z.object({
          icon: z.enum(ICON_NAMES).describe("icon name that fits the label"),
          label: short(24, "2-4 word label"),
          detail: short(64, "one short line"),
        }),
      )
      .min(2)
      .max(4),
  }),
  minDuration: (p) => 1.8 + p.features.length * 1.1,
  render: (p, c) => {
    // Spotlight synced to the voice: all cards dim, the one being talked about lifts and glows,
    // then everything returns together before the cut.
    const cues = cueTimes(p.features.map((f: any) => `${f.label} ${f.detail}`), c);
    const endAll = Math.max(cues[cues.length - 1] + 1.1, Math.min(c.duration - 0.9, (c.spokenUntil || c.duration) + 0.1));
    const cards = p.features
      .map((f: any, i: number) => {
        // NOTE: no var() inside an inline animation shorthand. HyperFrames seeks by overriding the
        // animation-delay longhand, and Chrome drops a shorthand holding an unresolved var() when patched.
        const EASE = "cubic-bezier(.16,1,.3,1)";
        const anims = [
          `lr-rise .8s ${EASE} ${(0.45 + i * 0.12).toFixed(2)}s both`,
          `fg-dim .4s ease ${Math.max(0.2, cues[0] - 0.2).toFixed(2)}s forwards`,
          `fg-on .45s ${EASE} ${cues[i].toFixed(2)}s forwards`,
          ...(i < cues.length - 1 ? [`fg-off .45s ease ${cues[i + 1].toFixed(2)}s forwards`] : []),
          `fg-all .5s ease ${endAll.toFixed(2)}s forwards`,
        ];
        return `<div class="fg-card" style="animation:${anims.join(",")}">
          <div class="fg-ic">${iconSvg(f.icon, 46, 1.5)}</div><div class="fg-l">${esc(f.label)}</div><div class="fg-d">${esc(f.detail)}</div></div>`;
      })
      .join("");
    const cols = c.portrait ? 1 : Math.min(p.features.length, p.features.length === 4 ? 2 : 3);
    return {
      html: `<div class="lr-col lr-center fg">
        <h2 class="lr-h2 lr-in" style="${d(0.1)}">${esc(p.title)}</h2>
        <div class="fg-grid">${cards}</div></div>`,
      css: `.fg-grid{display:grid;grid-template-columns:repeat(${cols},minmax(0,1fr));gap:${c.portrait ? 28 : 36}px;width:${c.portrait ? 86 : cols === 2 ? 62 : 84}%;margin-top:56px}
        .fg-card{background:linear-gradient(180deg,rgba(255,255,255,.055),rgba(255,255,255,.015));border:1px solid rgba(255,255,255,.08);border-radius:26px;padding:${c.portrait ? "34px 36px" : "40px 40px 44px"};text-align:left;box-shadow:inset 0 1px 0 rgba(255,255,255,.07),0 40px 90px -45px rgba(0,0,0,.95)}
        .fg-ic{width:84px;height:84px;display:grid;place-items:center;border-radius:20px;color:var(--accent);background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.09);margin-bottom:30px}
        @keyframes fg-dim{to{opacity:.38;transform:none}}
        @keyframes fg-on{to{opacity:1;transform:translateY(-12px) scale(1.035);border-color:color-mix(in srgb,var(--accent) 55%,transparent);box-shadow:inset 0 1px 0 rgba(255,255,255,.12),0 0 0 1px color-mix(in srgb,var(--accent) 18%,transparent),0 40px 100px -30px color-mix(in srgb,var(--primary) 70%,transparent)}}
        @keyframes fg-off{to{opacity:.38;transform:none;border-color:rgba(255,255,255,.08);box-shadow:inset 0 1px 0 rgba(255,255,255,.07),0 40px 90px -45px rgba(0,0,0,.95)}}
        @keyframes fg-all{to{opacity:1;transform:none;border-color:rgba(255,255,255,.1);box-shadow:inset 0 1px 0 rgba(255,255,255,.07),0 40px 90px -45px rgba(0,0,0,.95)}}
        .fg-l{font-size:40px;font-weight:700;letter-spacing:-.02em}
        .fg-d{font-size:28px;color:var(--muted);margin-top:12px;line-height:1.4}`,
    };
  },
  example: {
    message: "Show the three core capabilities",
    props: {
      title: "Everything runs on your machine",
      features: [
        { icon: "cpu", label: "Local models", detail: "Storyboard written by Ollama models" },
        { icon: "waveform", label: "Natural voice", detail: "Voice-over checked by speech-to-text" },
        { icon: "film", label: "Real renders", detail: "HTML scenes rendered to MP4" },
      ],
    },
    narration: "Local models write it, a natural voice reads it, and real renders bring it to life.",
  },
});

const screenshotShowcase = defineBlock({
  id: "screenshot-showcase",
  name: "Product shot",
  description: "A product screenshot in a sleek window frame with a slow camera move and a title. Use when a screenshot asset fits.",
  purposes: ["reveal", "feature", "demo"],
  schema: z.object({
    title: short(48, "title shown with the shot"),
    caption: z.string().max(80).describe("one short supporting line, may be empty"),
    asset: z.string().describe('asset id from the asset list, or "none"'),
    motion: z.enum(["zoom-in", "pan-left", "pan-up", "tilt"]).describe("camera move"),
  }),
  minDuration: () => 4,
  render: (p, c) => {
    const url = p.asset && p.asset !== "none" ? c.assetUrl(p.asset) : null;
    const moves: Record<string, string> = {
      "zoom-in": "from{transform:scale(1)}to{transform:scale(1.14)}",
      "pan-left": "from{transform:scale(1.15) translateX(4%)}to{transform:scale(1.15) translateX(-4%)}",
      "pan-up": "from{transform:scale(1.15) translateY(5%)}to{transform:scale(1.15) translateY(-5%)}",
      tilt: "from{transform:perspective(1600px) rotateX(14deg) scale(.96)}to{transform:perspective(1600px) rotateX(0) scale(1.04)}",
    };
    const inner = url
      ? `<img class="ss-img" src="${esc(url)}" alt=""/>`
      : `<div class="ss-mock"><div class="ss-side"></div><div class="ss-main">${[70, 45, 85, 60]
          .map((w, i) => `<div class="ss-bar lr-grow" style="width:${w}%;${d(0.6 + i * 0.15)}"></div>`)
          .join("")}<div class="ss-chart">${[40, 65, 50, 80, 72, 95]
          .map((h, i) => `<i class="lr-growy" style="height:${h}%;${d(0.9 + i * 0.08)}"></i>`)
          .join("")}</div></div></div>`;
    const kf = `ss-move-${c.sceneId}`;
    return {
      html: `<div class="lr-col lr-center ss">
        <h2 class="lr-h2 lr-in" style="${d(0.1)}">${esc(p.title)}</h2>
        ${p.caption ? `<p class="lr-sub lr-in" style="${d(0.3)};margin-top:14px">${esc(p.caption)}</p>` : ""}
        <div class="ss-win lr-pop" style="${d(0.35)}"><div class="ss-bar-top"><i></i><i></i><i></i></div>
          <div class="ss-view"><div class="ss-cam">${inner}</div></div></div></div>`,
      css: `.ss-win{margin-top:40px;width:${c.portrait ? 90 : 60}%;border-radius:22px;overflow:hidden;background:var(--surface);border:1px solid color-mix(in srgb,var(--text) 12%,transparent);box-shadow:0 60px 140px -40px color-mix(in srgb,var(--primary) 55%,transparent)}
        .ss-bar-top{height:44px;display:flex;gap:10px;align-items:center;padding:0 18px;background:color-mix(in srgb,var(--surface) 80%,#000)}
        .ss-bar-top i{width:14px;height:14px;border-radius:50%;background:color-mix(in srgb,var(--text) 25%,transparent)}
        .ss-view{aspect-ratio:${c.portrait ? "4/5" : "16/10"};overflow:hidden;position:relative}
        .ss-cam{position:absolute;inset:0;animation:${kf} ${c.duration.toFixed(2)}s cubic-bezier(.4,0,.2,1) both}
        @keyframes ${kf}{${moves[p.motion] ?? moves["zoom-in"]}}
        .ss-img{width:100%;height:100%;object-fit:cover;object-position:top center;display:block}
        .ss-mock{display:flex;height:100%}
        .ss-side{width:22%;background:color-mix(in srgb,var(--text) 5%,transparent)}
        .ss-main{flex:1;padding:6%;display:flex;flex-direction:column;gap:22px}
        .ss-bar{height:26px;border-radius:13px;background:color-mix(in srgb,var(--text) 12%,transparent)}
        .ss-chart{flex:1;display:flex;align-items:flex-end;gap:4%;padding-top:20px}
        .ss-chart i{flex:1;border-radius:10px 10px 0 0;background:linear-gradient(180deg,var(--accent),var(--primary))}`,
    };
  },
  example: {
    message: "Show the storyboard editor",
    props: { title: "Edit every scene, live", caption: "Change a line and the preview updates", asset: "none", motion: "zoom-in" },
    narration: "Every scene is editable, and the preview updates as you type.",
  },
});

const photo = defineBlock({
  id: "photo",
  name: "Photo",
  description: "A full-screen photo with a cinematic camera move and a headline over it. Use when a photo asset fits the beat.",
  purposes: ["hook", "problem", "reveal", "feature", "proof"],
  schema: z.object({
    title: short(56, "headline shown over the photo"),
    caption: z.string().max(90).describe("one short supporting line, may be empty"),
    asset: z.string().describe("image asset id from the asset list"),
    motion: z
      .enum(["push-in", "pull-out", "pan-left", "pan-right", "rush-in", "tilt-up", "orbit"])
      .describe("camera move: push-in/pull-out/pans are calm; rush-in, tilt-up and orbit are dynamic"),
  }),
  minDuration: () => 4,
  validate: (p) => (p.asset && p.asset !== "none" ? [] : ["photo needs an image asset id from the asset list"]),
  render: (p, c) => {
    // Full-bleed photo with a slow camera move; a theme-tinted scrim keeps the headline legible on any
    // image. The credit comes from the asset record (license data), never from the model.
    const url = p.asset && p.asset !== "none" ? c.assetUrl(p.asset) : null;
    const credit = p.asset ? c.assetCredit(p.asset) : "";
    const moves: Record<string, string> = {
      "push-in": "from{transform:scale(1.04)}to{transform:scale(1.16)}",
      "pull-out": "from{transform:scale(1.18)}to{transform:scale(1.05)}",
      "pan-left": "from{transform:scale(1.14) translateX(3.5%)}to{transform:scale(1.14) translateX(-3.5%)}",
      "pan-right": "from{transform:scale(1.14) translateX(-3.5%)}to{transform:scale(1.14) translateX(3.5%)}",
      "rush-in": "from{transform:scale(1.02) rotate(-1.2deg)}to{transform:scale(1.3) rotate(.4deg)}",
      "tilt-up": "from{transform:scale(1.18) translateY(5%)}to{transform:scale(1.18) translateY(-5%)}",
      orbit: "from{transform:scale(1.24) translateX(-4%) rotate(-1.6deg)}to{transform:scale(1.24) translateX(4%) rotate(1.2deg)}",
    };
    // With a framed card the camera moves the card itself, in 3D, over the blurred backdrop.
    const cardMoves: Record<string, string> = {
      "push-in": "from{transform:perspective(1600px) scale(.9)}to{transform:perspective(1600px) scale(1.04)}",
      "pull-out": "from{transform:perspective(1600px) scale(1.1)}to{transform:perspective(1600px) scale(.96)}",
      "pan-left": "from{transform:perspective(1600px) translateX(9%) rotateY(-18deg)}to{transform:perspective(1600px) translateX(-2%) rotateY(-3deg)}",
      "pan-right": "from{transform:perspective(1600px) translateX(-9%) rotateY(18deg)}to{transform:perspective(1600px) translateX(2%) rotateY(3deg)}",
      "rush-in": "from{transform:perspective(1600px) scale(.62) rotate(-4deg)}35%{transform:perspective(1600px) scale(1) rotate(0)}to{transform:perspective(1600px) scale(1.07) rotate(.5deg)}",
      "tilt-up": "from{transform:perspective(1600px) translateY(10%) rotateX(22deg)}to{transform:perspective(1600px) translateY(-1%) rotateX(0)}",
      orbit: "from{transform:perspective(1600px) rotateY(-26deg) rotateZ(-1.5deg) scale(.94)}to{transform:perspective(1600px) rotateY(12deg) rotateZ(1deg) scale(1.02)}",
    };
    const kf = `ph-move-${c.sceneId}`;
    const lit = spokenTimes(words(p.title), c, 0.5, 0.12);
    // Full-bleed only when the photo is sharp enough to cover the frame (with the camera move's zoom);
    // otherwise a framed card over a blurred copy of itself, so a ~1000 px web photo still looks crisp.
    const size = p.asset ? c.assetSize(p.asset) : null;
    const upscale = size ? Math.max(c.width / size.width, c.height / size.height) * 1.16 : 1;
    const card = !!url && upscale > 1.3;
    const ar = size ? size.width / size.height : 1.5;
    const title = words(p.title)
      .map((w, i) => `<span class="ph-w" style="animation-delay:${Math.max(0.35, lit[i] - 0.05).toFixed(2)}s">${esc(w)}</span>`)
      .join(" ");
    return {
      html: `<div class="ph${card ? " ph-card-mode" : ""}">
        ${
          card
            ? `<div class="ph-back"><img src="${esc(url!)}" alt=""/></div><div class="ph-card"><div class="ph-cam"><img class="ph-img" src="${esc(url!)}" alt=""/></div></div>`
            : `<div class="ph-cam">${url ? `<img class="ph-img" src="${esc(url)}" alt=""/>` : `<div class="ph-none"></div>`}</div>`
        }
        <div class="ph-scrim"></div>
        <div class="ph-text">
          <h2 class="ph-t">${title}</h2>
          ${p.caption ? `<p class="ph-c lr-in" style="${d(Math.max(0.9, (lit[lit.length - 1] ?? 0.9) + 0.2))}">${esc(p.caption)}</p>` : ""}
        </div>
        ${credit ? `<div class="ph-credit lr-in" style="${d(0.8)}">${esc(credit)}</div>` : ""}
      </div>`,
      // The stage pads content into a safe area (6% / 5%), and its transformed wrapper is the containing
      // block, so the photo bleeds out by exactly that padding to reach the frame edges.
      css: `.ph{position:absolute;inset:-${Math.round(c.height * 0.06)}px -${Math.round(c.width * 0.05)}px;overflow:hidden}
        .ph-cam{position:absolute;inset:0;animation:${kf} ${(c.duration + 0.6).toFixed(2)}s cubic-bezier(.33,0,.2,1) both}
        @keyframes ${kf}{${moves[p.motion] ?? moves["push-in"]}}
        .ph-img{width:100%;height:100%;object-fit:cover;display:block;filter:saturate(1.04) contrast(1.03)}
        .ph-none{position:absolute;inset:0;background:radial-gradient(120% 90% at 30% 20%,color-mix(in srgb,var(--primary) 35%,var(--surface)),var(--background))}
        .ph-scrim{position:absolute;inset:0;background:linear-gradient(${c.portrait ? "0deg" : "12deg"},color-mix(in srgb,var(--background) 92%,transparent) 0%,color-mix(in srgb,var(--background) 55%,transparent) 38%,transparent 68%),linear-gradient(180deg,color-mix(in srgb,var(--background) 35%,transparent),transparent 25%)}
        .ph-text{position:absolute;left:${c.portrait ? 7 : 7}%;right:${c.portrait ? 7 : 30}%;bottom:${c.portrait ? 14 : 13}%;text-align:left}
        .ph-t{font-size:${c.portrait ? 76 : 92}px;font-weight:780;letter-spacing:-.03em;line-height:1.05;margin:0;text-wrap:balance;text-shadow:0 2px 30px rgba(0,0,0,.35)}
        .ph-w{display:inline-block;animation:lr-rise .7s var(--ease) both}
        .ph-c{font-size:${c.portrait ? 36 : 38}px;color:color-mix(in srgb,var(--text) 82%,transparent);line-height:1.35;margin:26px 0 0;max-width:30ch}
        .ph-credit{position:absolute;right:3.2%;bottom:4.2%;max-width:44%;font-size:19px;line-height:1.3;color:rgba(255,255,255,.62);text-align:right;text-shadow:0 1px 8px rgba(0,0,0,.6)}
        .ph-back{position:absolute;inset:-8%}
        .ph-back img{width:100%;height:100%;object-fit:cover;filter:blur(56px) saturate(1.25) brightness(.42);transform:scale(1.1)}
        .ph-card{position:absolute;${c.portrait ? "left:8%;right:8%;top:9%" : "right:7.5%;top:50%;translate:0 -50%"};${c.portrait ? "" : `height:${Math.min(66, Math.round((0.5 * c.width) / ar / c.height * 100))}%;`}aspect-ratio:${ar.toFixed(3)};border-radius:28px;overflow:hidden;border:1px solid rgba(255,255,255,.14);box-shadow:0 70px 140px -50px rgba(0,0,0,.9),0 0 0 1px rgba(0,0,0,.25)}
        .ph-card{animation:ph-fade .5s ease .1s both,${kf}-card ${(c.duration + 0.4).toFixed(2)}s cubic-bezier(.22,.8,.24,1) both}
        @keyframes ph-fade{from{opacity:0}to{opacity:1}}
        @keyframes ${kf}-card{${cardMoves[p.motion] ?? cardMoves["push-in"]}}
        .ph-card .ph-cam{animation-name:${kf}-in}
        @keyframes ${kf}-in{from{transform:scale(1.0)}to{transform:scale(1.08)}}
        .ph-card-mode .ph-scrim{background:linear-gradient(90deg,color-mix(in srgb,var(--background) 55%,transparent),transparent 60%)}
        .ph-card-mode .ph-text{${c.portrait ? "left:8%;right:8%;bottom:12%" : "left:7.5%;right:auto;width:35%;top:50%;bottom:auto;translate:0 -50%"}}
        .ph-card-mode .ph-t{font-size:${c.portrait ? 72 : 76}px}`,
    };
  },
  example: {
    message: "Recording a voice-over used to need a studio",
    props: { title: "No studio required.", caption: "The voice-over is generated and checked on your machine", asset: "asset_example", motion: "push-in" },
    narration: "You used to need a studio for this. Now the voice is generated, and checked, right on your machine.",
  },
});

const statCounter = defineBlock({
  id: "stat-counter",
  name: "Stat counter",
  description: "1-3 big numbers that count up, each with a short label. Only for numbers stated in the brief.",
  purposes: ["proof", "hook", "problem"],
  schema: z.object({
    title: z.string().max(48).describe("optional title, may be empty"),
    stats: z
      .array(
        z.object({
          value: z.number().min(0).max(1e9).describe("the number"),
          prefix: z.string().max(3).describe('e.g. "$" or empty'),
          suffix: z.string().max(6).describe('e.g. "x", "%", "ms", "k+" or empty'),
          label: short(30, "what the number means"),
        }),
      )
      .min(1)
      .max(3),
  }),
  minDuration: (p) => 2.6 + p.stats.length * 0.5,
  render: (p, c) => {
    // Each stat appears and counts up when the voice mentions it.
    const SMALL = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];
    const cues = cueTimes(p.stats.map((s: any) => `${SMALL[s.value] ?? ""} ${s.label}`), c, 0.45);
    const cells = p.stats
      .map((s: any, i: number) => {
        const delay = Math.max(0.4, cues[i]);
        const isInt = Number.isInteger(s.value);
        const prop = `--lrn-${c.sceneId}-${i}`.replace(/[^a-zA-Z0-9_-]/g, "");
        const num = isInt
          ? `<span class="sc-num" style="animation:sc-${prop.slice(2)} 1.6s cubic-bezier(.16,1,.3,1) ${delay.toFixed(2)}s both;counter-reset:n var(${prop})"></span>`
          : `<span>${esc(s.value)}</span>`;
        const kf = isInt
          ? `@property ${prop}{syntax:'<integer>';inherits:false;initial-value:0}
             @keyframes sc-${prop.slice(2)}{from{${prop}:0}to{${prop}:${Math.round(s.value)}}}`
          : "";
        return {
          html: `<div class="sc-cell lr-in" style="${d(delay - 0.15)}"><div class="sc-v">${s.prefix ? `<span class="sc-u">${esc(s.prefix)}</span>` : ""}${num}${s.suffix ? `<span class="sc-u">${esc(s.suffix)}</span>` : ""}</div><div class="sc-l">${esc(s.label)}</div></div>`,
          kf,
        };
      });
    return {
      html: `<div class="lr-col lr-center">${p.title ? `<h2 class="lr-h2 lr-in" style="${d(0.1)}">${esc(p.title)}</h2>` : ""}
        <div class="sc-row">${cells.map((x: any) => x.html).join("")}</div></div>`,
      css: `${cells.map((x: any) => x.kf).join("\n")}
        .sc-row{display:flex;flex-direction:${c.portrait ? "column" : "row"};margin-top:64px;align-items:stretch}
        .sc-cell{padding:${c.portrait ? "36px 0" : "0 80px"};text-align:center}
        .sc-cell+.sc-cell{${c.portrait ? "border-top" : "border-left"}:1px solid rgba(255,255,255,.1)}
        .sc-v{font-size:${p.stats.length > 2 && !c.portrait ? 128 : 156}px;font-weight:760;letter-spacing:-.045em;line-height:1;font-variant-numeric:tabular-nums;color:var(--text)}
        .sc-u{font-size:.5em;font-weight:600;letter-spacing:-.01em;color:var(--accent);margin:0 .06em}
        .sc-num::after{content:counter(n)}
        .sc-l{font-size:30px;color:var(--muted);margin-top:18px}`,
    };
  },
  example: {
    message: "Show that it runs on modest hardware",
    props: {
      title: "Built for a laptop",
      stats: [
        { value: 8, prefix: "", suffix: "GB", label: "of GPU memory is enough" },
        { value: 1080, prefix: "", suffix: "p", label: "video export" },
      ],
    },
    narration: "Eight gigabytes of GPU memory is enough, and it exports crisp ten-eighty p video.",
  },
});

const flowDiagram = defineBlock({
  id: "flow-diagram",
  name: "Flow diagram",
  description: "2-5 process steps with icons that light up in order along a flowing connector. Use for how-it-works or pipelines.",
  purposes: ["feature", "demo"],
  schema: z.object({
    title: short(48, "diagram title"),
    steps: z
      .array(
        z.object({
          icon: z.enum(ICON_NAMES).describe("icon name that fits the step"),
          label: short(18, "1-2 word step name"),
          detail: z.string().max(42).describe("tiny caption, may be empty"),
        }),
      )
      .min(2)
      .max(5),
  }),
  minDuration: (p) => 2.2 + p.steps.length * 0.9,
  render: (p, c) => {
    const v = c.portrait;
    const n = p.steps.length;
    // Cards arrive quickly in a dimmed state, then each activates when the voice reaches that step,
    // with the connector drawing (and a light pulse travelling) from the previous step to it.
    const enter = (i: number) => 0.35 + i * 0.1;
    const cues = cueTimes(p.steps.map((s: any) => `${s.label} ${s.detail ?? ""}`), c, 0.95);
    const act = (i: number) => cues[i];
    const gap = v ? 70 : 72;
    const cardW = v ? 680 : Math.round(Math.min(420, (c.width * 0.9 - (n - 1) * gap) / n));
    const parts: string[] = [];
    p.steps.forEach((s: any, i: number) => {
      if (i > 0) {
        const from = act(i - 1) + 0.1;
        const len = Math.max(0.3, act(i) - from - 0.05);
        parts.push(`<div class="fd-link"><i class="fd-fill" style="--a:${from.toFixed(2)}s;--l:${len.toFixed(2)}s"></i><b class="fd-pulse" style="--a:${from.toFixed(2)}s;--l:${len.toFixed(2)}s"></b></div>`);
      }
      parts.push(`<div class="fd-node" style="--e:${enter(i).toFixed(2)}s;--a:${act(i).toFixed(2)}s">
        <div class="fd-top"><span class="fd-ic">${iconSvg(s.icon, 52, 1.5)}</span><span class="fd-k">${String(i + 1).padStart(2, "0")}</span></div>
        <div class="fd-l">${esc(s.label)}</div>${s.detail ? `<div class="fd-d">${esc(s.detail)}</div>` : ""}</div>`);
    });
    return {
      html: `<div class="lr-col lr-center"><h2 class="lr-h2 lr-in" style="${d(0.1)}">${esc(p.title)}</h2><div class="fd-row">${parts.join("")}</div></div>`,
      css: `.fd-row{display:flex;flex-direction:${v ? "column" : "row"};align-items:stretch;margin-top:80px}
        .fd-node{box-sizing:border-box;width:${cardW}px;min-height:${v ? 0 : 330}px;padding:42px 40px 46px;border-radius:30px;text-align:left;
          background:linear-gradient(180deg,rgba(255,255,255,.055),rgba(255,255,255,.015));border:1px solid rgba(255,255,255,.08);
          box-shadow:inset 0 1px 0 rgba(255,255,255,.06),0 30px 80px -40px rgba(0,0,0,.9);
          opacity:0;animation:fd-enter .8s var(--ease) var(--e) forwards,fd-on .6s ease-out var(--a) forwards}
        @keyframes fd-enter{from{opacity:0;transform:translateY(28px)}to{opacity:.42;transform:none}}
        @keyframes fd-on{from{opacity:.42;border-color:rgba(255,255,255,.08);box-shadow:inset 0 1px 0 rgba(255,255,255,.06),0 30px 80px -40px rgba(0,0,0,.9)}
          to{opacity:1;border-color:color-mix(in srgb,var(--accent) 42%,transparent);box-shadow:inset 0 1px 0 rgba(255,255,255,.1),0 0 0 1px color-mix(in srgb,var(--accent) 10%,transparent),0 30px 90px -30px color-mix(in srgb,var(--primary) 55%,transparent)}}
        .fd-top{display:flex;align-items:center;justify-content:space-between;margin-bottom:44px}
        .fd-ic{color:var(--accent);display:grid}
        .fd-k{font:500 28px var(--mono);letter-spacing:.06em;color:var(--muted)}
        .fd-l{font-size:50px;font-weight:700;letter-spacing:-.025em;color:var(--text)}
        .fd-d{font-size:31px;line-height:1.35;color:var(--muted);margin-top:14px}
        .fd-link{position:relative;flex:none;align-self:center;${v ? "width:2px;height:" + gap + "px" : "height:2px;width:" + gap + "px"};background:rgba(255,255,255,.1)}
        .fd-fill{position:absolute;inset:0;background:linear-gradient(${v ? "180deg" : "90deg"},color-mix(in srgb,var(--accent) 20%,transparent),var(--accent));transform-origin:${v ? "top" : "left"};transform:${v ? "scaleY(0)" : "scaleX(0)"};animation:${v ? "lr-growy" : "lr-sweep"} var(--l) cubic-bezier(.65,0,.35,1) var(--a) forwards}
        .fd-pulse{position:absolute;${v ? "left:-5px;top:0" : "top:-5px;left:0"};width:12px;height:12px;border-radius:50%;background:#fff;box-shadow:0 0 14px 4px var(--accent);opacity:0;animation:fd-travel var(--l) cubic-bezier(.65,0,.35,1) var(--a) forwards}
        @keyframes fd-travel{0%{opacity:0;${v ? "top:0" : "left:0"}}15%{opacity:1}85%{opacity:1}100%{opacity:0;${v ? "top:calc(100% - 12px)" : "left:calc(100% - 12px)"}}}`,
    };
  },
  example: {
    message: "Explain how LocalReel turns a brief into a video",
    props: {
      title: "How it works",
      steps: [
        { icon: "pencil", label: "Describe", detail: "a few lines about your product" },
        { icon: "cpu", label: "Plan", detail: "a local model writes every scene" },
        { icon: "mic", label: "Voice", detail: "narration, checked by ear" },
        { icon: "film", label: "Render", detail: "HTML scenes to MP4" },
      ],
    },
    narration: "Describe your product. A local model plans every scene, voices it, and renders the video.",
  },
});

const codeSnippet = defineBlock({
  id: "code-snippet",
  name: "Code snippet",
  description: "An editor window where a short code sample types itself in. Use for APIs, CLIs or config.",
  purposes: ["demo", "feature"],
  schema: z.object({
    title: short(48, "title above the editor"),
    filename: short(28, "file name shown in the tab, e.g. main.py or terminal"),
    code: z.string().min(1).max(420).describe("2-10 short lines of real-looking code, use \\n for newlines"),
  }),
  minDuration: (p) => 2 + Math.min(String(p.code).split("\n").length, 10) * 0.45,
  // Small models often write one long line; wrapping it is cheaper and more reliable than a retry.
  repair: (p) => {
    const out: string[] = [];
    for (const raw of String(p.code).replace(/\t/g, "  ").replace(/\\n/g, "\n").split("\n")) {
      let line = raw.trimEnd();
      const indent = line.match(/^\s*/)?.[0] ?? "";
      while (line.length > 56) {
        const cut = Math.max(line.lastIndexOf(" ", 56), line.lastIndexOf(",", 56) + 1, 24);
        out.push(line.slice(0, cut).trimEnd());
        line = indent + "  " + line.slice(cut).trimStart();
      }
      out.push(line);
    }
    return { ...p, code: out.slice(0, 10).join("\n") };
  },
  validate: (p) => {
    const lines = String(p.code).split("\n");
    const errs: string[] = [];
    if (lines.length > 10) errs.push("code must be 10 lines or fewer");
    if (lines.some((l) => l.length > 56)) errs.push("each code line must be 56 characters or fewer");
    return errs;
  },
  render: (p, c) => {
    const lines = String(p.code).replace(/\t/g, "  ").split("\n").slice(0, 10);
    const budget = Math.max(1.2, c.duration - 1.6);
    const per = Math.min(0.55, budget / Math.max(lines.length, 1));
    const body = lines
      .map((l, i) => {
        const chars = Math.max(l.length, 1);
        return `<div class="cs-line"><span class="cs-no">${i + 1}</span><span class="cs-tx" style="--d:${(0.7 + i * per).toFixed(2)}s;--dur:${Math.max(0.2, per * 0.85).toFixed(2)}s;--ch:${chars}">${highlight(l) || "&nbsp;"}</span></div>`;
      })
      .join("");
    return {
      html: `<div class="lr-col lr-center"><h2 class="lr-h2 lr-in" style="${d(0.1)}">${esc(p.title)}</h2>
        <div class="cs-win lr-pop" style="${d(0.3)}"><div class="cs-tab"><i></i><i></i><i></i><span>${esc(p.filename)}</span></div><div class="cs-body">${body}</div></div></div>`,
      css: `.cs-win{margin-top:48px;width:${c.portrait ? 92 : 64}%;background:#0d0d14;border:1px solid color-mix(in srgb,var(--text) 12%,transparent);border-radius:22px;overflow:hidden;text-align:left;box-shadow:0 50px 120px -40px color-mix(in srgb,var(--primary) 55%,transparent)}
        .cs-tab{display:flex;align-items:center;gap:10px;padding:16px 20px;background:#15151f;font:500 28px var(--mono);color:var(--muted)}
        .cs-tab i{width:13px;height:13px;border-radius:50%;background:#33334a}.cs-tab span{margin-left:14px}
        .cs-body{padding:28px 10px 34px;font:500 ${c.portrait ? 26 : 30}px/1.6 var(--mono);color:#e6e6f0}
        .cs-line{display:flex;white-space:pre}.cs-no{width:64px;text-align:right;padding-right:26px;color:#4a4a63;flex:none}
        .cs-tx{clip-path:inset(0 100% 0 0);animation:lr-type var(--dur) steps(var(--ch),end) both;animation-delay:var(--d)}
        .tk-k{color:#c792ea}.tk-s{color:#c3e88d}.tk-n{color:#f78c6c}.tk-c{color:#5c6370;font-style:italic}.tk-f{color:#82aaff}`,
    };
  },
  example: {
    message: "Show that everything is scriptable through the local API",
    props: {
      title: "Script it from the terminal",
      filename: "terminal",
      code: "# write the storyboard\ncurl -X POST localhost:8790/api/projects/$ID/storyboard\n\n# render a draft\ncurl -X POST localhost:8790/api/projects/$ID/render",
    },
    narration: "Everything in the app is also a local API call, so you can script it.",
  },
});

const quote = defineBlock({
  id: "quote",
  name: "Quote",
  description: "A real testimonial copied from the brief, with author and role. Never invent one.",
  // Not auto-selected: a model must never invent testimonials. Users pick it for real quotes.
  purposes: [],
  schema: z.object({
    quote: short(140, "the quote, no quotation marks"),
    author: short(36, "person's name"),
    role: z.string().max(44).describe("role and company, may be empty"),
  }),
  minDuration: (p) => 2 + words(p.quote).length * 0.22,
  render: (p, c) => ({
    html: `<div class="lr-col lr-center"><div class="qt-mark lr-pop" style="${d(0.1)}">“</div>
      <p class="qt-q lr-in" style="${d(0.3)}">${esc(p.quote)}</p>
      <div class="qt-a lr-in" style="${d(0.9)}"><b>${esc(p.author)}</b>${p.role ? ` · ${esc(p.role)}` : ""}</div></div>`,
    css: `.qt-mark{font-size:220px;line-height:.6;height:110px;font-weight:800}
      .qt-mark{background:linear-gradient(135deg,var(--primary),var(--accent));-webkit-background-clip:text;background-clip:text;color:transparent}
      .qt-q{font-size:${c.portrait ? 60 : 66}px;line-height:1.25;font-weight:600;letter-spacing:-.015em;max-width:${c.portrait ? 88 : 72}%;margin:24px 0 0;text-wrap:balance}
      .qt-a{font-size:32px;color:var(--muted);margin-top:40px}.qt-a b{color:var(--text)}`,
  }),
  example: {
    message: "A real customer quote from the brief",
    props: { quote: "Paste the customer's exact words here.", author: "Customer name", role: "Role, company" },
    narration: "Read the real quote, attributed to its author.",
  },
});

const ctaOutro = defineBlock({
  id: "cta-outro",
  name: "Call to action",
  description: "Closing card: product name, tagline, and the URL/button only if the brief gives them.",
  purposes: ["cta"],
  schema: z.object({
    product: short(28, "product name"),
    tagline: short(64, "closing tagline"),
    url: z.string().max(40).describe("website or repo, may be empty"),
    button: z.string().max(22).describe('button text like "Get started", may be empty'),
  }),
  minDuration: () => 3.5,
  render: (p, c) => ({
    html: `<div class="lr-col lr-center">
      <div class="co-p lr-grad lr-pop" style="${d(0.15)}">${esc(p.product)}</div>
      <p class="lr-sub lr-in" style="${d(0.55)};font-size:${c.portrait ? 44 : 48}px">${esc(p.tagline)}</p>
      <div class="co-row lr-in" style="${d(0.95)}">
        ${p.button ? `<span class="co-btn">${esc(p.button)}</span>` : ""}
        ${p.url ? `<span class="co-url">${esc(p.url)}</span>` : ""}
      </div></div>`,
    css: `.co-p{font-size:${c.portrait ? 120 : 156}px;font-weight:800;letter-spacing:-.05em;line-height:1;color:var(--text)}
      .co-row{display:flex;flex-direction:${c.portrait ? "column" : "row"};gap:24px;align-items:center;margin-top:56px}
      .co-btn{font-size:32px;font-weight:600;padding:22px 44px;border-radius:999px;color:var(--bg);background:var(--text)}
      .co-url{font:500 30px var(--mono);color:var(--muted);padding:20px 34px;border-radius:999px;border:1px solid rgba(255,255,255,.14)}`,
  }),
  example: {
    message: "Close on the product name and promise",
    props: { product: "LocalReel", tagline: "Launch videos, made locally.", url: "", button: "" },
    narration: "LocalReel. Launch videos, made on your own machine.",
  },
});

/**
 * Screen-recording / screenshot of the real product with a virtual camera:
 * the window swoops in, then the camera eases between focus points (zoom into a region, hold, glide on).
 */
const appDemo = defineBlock({
  id: "app-demo",
  name: "App demo (camera)",
  description: "A real screen recording or screenshot of the product with smooth camera zooms into key areas. Best for demos.",
  purposes: ["demo", "feature", "reveal"],
  schema: z.object({
    title: z.string().max(48).describe("short caption above the window, may be empty"),
    asset: z.string().describe("video or image asset id"),
    mediaStart: z.number().min(0).max(3600).describe("seconds into the recording to start from"),
    speed: z.number().min(0.25).max(8).describe("playback speed of the recording, 1 = real time"),
    shots: z
      .array(
        z.object({
          at: z.number().min(0).max(30).describe("seconds into the scene when the camera starts moving here"),
          x: z.number().min(0).max(1).describe("focus point, 0 = left edge, 1 = right edge"),
          y: z.number().min(0).max(1).describe("focus point, 0 = top, 1 = bottom"),
          zoom: z.number().min(1).max(3).describe("1 = whole screen, 2 = twice as close"),
        }),
      )
      .min(1)
      .max(8),
  }),
  minDuration: (p) => Math.max(3.5, Math.max(...p.shots.map((s: any) => s.at)) + 1.8),
  repair: (p) => ({
    ...p,
    shots: [...p.shots]
      .sort((a: any, b: any) => a.at - b.at)
      .map((s: any) => {
        const z = Math.max(1, Math.min(3, s.zoom));
        const lo = 0.5 / z;
        return { at: s.at, zoom: z, x: Math.min(1 - lo, Math.max(lo, s.x)), y: Math.min(1 - lo, Math.max(lo, s.y)) };
      }),
  }),
  render: (p, c) => {
    const url = c.assetUrl(p.asset);
    const isVideo = !!url && /\.(mp4|webm|mov)$/i.test(url);
    const D = c.duration;
    const MOVE = 1.0; // seconds per camera move
    const tf = (s: any) => {
      // Clamp so the camera never reveals past the edge of the footage.
      const z = Math.max(1, Math.min(3, s.zoom));
      const lo = 0.5 / z;
      const x = Math.min(1 - lo, Math.max(lo, s.x));
      const y = Math.min(1 - lo, Math.max(lo, s.y));
      return `translate(${((0.5 - x * z) * 100).toFixed(3)}%,${((0.5 - y * z) * 100).toFixed(3)}%) scale(${z.toFixed(3)})`;
    };
    // Keyframes: hold each shot, then ease to the next over MOVE seconds starting at its `at`.
    const frames: string[] = [`0%{transform:${tf(p.shots[0])}}`];
    for (let i = 1; i < p.shots.length; i++) {
      const a = Math.min(D, Math.max(0, p.shots[i].at));
      const b = Math.min(D, a + MOVE);
      frames.push(`${((a / D) * 100).toFixed(3)}%{transform:${tf(p.shots[i - 1])};animation-timing-function:cubic-bezier(.65,0,.35,1)}`);
      frames.push(`${((b / D) * 100).toFixed(3)}%{transform:${tf(p.shots[i])}}`);
    }
    frames.push(`100%{transform:${tf(p.shots[p.shots.length - 1])}}`);
    const kf = `ad-cam-${c.sceneId}`;
    const media = !url
      ? `<div class="ad-missing">asset "${esc(p.asset)}" not found</div>`
      : isVideo
        ? `<video id="ad-v-${c.sceneId}" class="ad-media" src="${esc(url)}" muted playsinline data-start="${c.start.toFixed(3)}" data-duration="${D.toFixed(3)}" data-media-start="${p.mediaStart.toFixed(3)}" data-playback-rate="${p.speed}" data-track-index="2"></video>`
        : `<img class="ad-media" src="${esc(url)}" alt=""/>`;
    // The product is the hero: the window nearly fills the frame and the title is a small caption over it.
    const w = c.portrait ? 96 : 92;
    return {
      html: `<div class="ad">
        <div class="ad-stage"><div class="ad-win"><div class="ad-bar"><i></i><i></i><i></i></div>
          <div class="ad-view"><div class="ad-cam">${media}</div></div></div></div>
        ${p.title ? `<div class="ad-capwrap"><div class="ad-cap" style="${d(0.55)}">${esc(p.title)}</div></div>` : ""}</div>`,
      css: `.lr-stage{padding:0}
        .ad{position:relative;width:100%;height:100%;display:flex;align-items:center;justify-content:center}
        .ad-stage{width:${w}%;perspective:2400px}
        .ad-win{border-radius:20px;overflow:hidden;background:#0b0a0d;border:1px solid rgba(255,255,255,.1);box-shadow:0 60px 140px -40px rgba(0,0,0,.95),0 0 120px -30px color-mix(in srgb,var(--primary) 45%,transparent);transform-origin:50% 100%;animation:ad-in 1.2s cubic-bezier(.16,1,.3,1) .05s both}
        @keyframes ad-in{from{opacity:0;transform:translateY(120px) rotateX(18deg) scale(.92)}to{opacity:1;transform:none}}
        .ad-bar{height:34px;display:flex;gap:9px;align-items:center;padding:0 16px;background:#141217;border-bottom:1px solid rgba(255,255,255,.06)}
        .ad-bar i{width:12px;height:12px;border-radius:50%;background:rgba(255,255,255,.16)}
        .ad-capwrap{position:absolute;left:0;right:0;bottom:${c.portrait ? 120 : 54}px;display:flex;justify-content:center;pointer-events:none}
        .ad-cap{white-space:nowrap;font-size:36px;font-weight:650;letter-spacing:-.015em;color:#fff;padding:16px 30px;border-radius:999px;background:rgba(12,10,14,.72);border:1px solid rgba(255,255,255,.12);box-shadow:0 20px 50px -20px rgba(0,0,0,.9);backdrop-filter:blur(18px);animation:lr-rise .8s var(--ease) both;animation-delay:var(--d)}
        .ad-view{position:relative;overflow:hidden;aspect-ratio:${c.portrait ? "4/5" : "16/9"};background:#000}
        .ad-cam{position:absolute;inset:0;transform-origin:0 0;animation:${kf} ${D.toFixed(3)}s linear both}
        @keyframes ${kf}{${frames.join("")}}
        .ad-media{width:100%;height:100%;object-fit:cover;object-position:top left;display:block}
        .ad-missing{display:grid;place-items:center;height:100%;color:var(--muted);font-size:30px}`,
    };
  },
  example: {
    message: "Show the storyboard being written in the real app",
    props: {
      title: "Watch it write the film",
      asset: "asset_demo",
      mediaStart: 0,
      speed: 1,
      shots: [
        { at: 0, x: 0.5, y: 0.5, zoom: 1 },
        { at: 1.5, x: 0.35, y: 0.2, zoom: 1.8 },
        { at: 3.5, x: 0.6, y: 0.6, zoom: 1.4 },
      ],
    },
    narration: "A local model writes every scene, and you watch them land one by one.",
  },
});

// ---------- tiny syntax highlighter (deterministic, no deps) ----------
const KW =
  /\b(import|from|export|const|let|var|function|return|if|else|for|while|in|of|def|class|async|await|new|try|catch|with|as|fn|pub|use|struct|impl|match|package|func|type|interface|true|false|null|None|True|False)\b/;
function highlight(line: string): string {
  const re = /(#.*$|\/\/.*$)|("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`[^`]*`)|(\b\d+(?:\.\d+)?\b)|([A-Za-z_][A-Za-z0-9_]*)(?=\()|([A-Za-z_][A-Za-z0-9_]*)/g;
  let out = "";
  let last = 0;
  for (const m of line.matchAll(re)) {
    out += esc(line.slice(last, m.index));
    const [tok, com, str, num, fn, word] = m;
    if (com) out += `<span class="tk-c">${esc(tok)}</span>`;
    else if (str) out += `<span class="tk-s">${esc(tok)}</span>`;
    else if (num) out += `<span class="tk-n">${esc(tok)}</span>`;
    else if (fn) out += `<span class="tk-f">${esc(tok)}</span>`;
    else if (word && KW.test(word)) out += `<span class="tk-k">${esc(tok)}</span>`;
    else out += esc(tok);
    last = (m.index ?? 0) + tok.length;
  }
  return out + esc(line.slice(last));
}

export const BLOCKS: BlockDef[] = [...SHOT_BLOCKS, kineticTitle, statement, featureGrid, screenshotShowcase, photo, appDemo, statCounter, flowDiagram, codeSnippet, quote, ctaOutro];
export const BLOCK_MAP = new Map(BLOCKS.map((b) => [b.id, b]));
export const getBlock = (id: string) => {
  const b = BLOCK_MAP.get(id);
  if (!b) throw new Error(`Unknown block "${id}"`);
  return b;
};
export const blocksFor = (purpose: Purpose) => BLOCKS.filter((b) => b.purposes.includes(purpose));
