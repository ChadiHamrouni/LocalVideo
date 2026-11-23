import { getBlock, esc, type RenderCtx } from "../catalog/blocks.js";
import { ASPECT_SIZE, TRANSITIONS, type Project, type Scene, type TransitionId } from "../model.js";

/**
 * Looks: whole-film styles, so two videos don't share one aesthetic. Each sets a color grade (CSS
 * filter on the picture), film overlays, a display typeface for headlines and the music tempo
 * (shots are cut on its beat).
 */
export const LOOKS = {
  clean: { bpm: 104, grade: "none", display: "", letterbox: false, grain: 0.075, leaks: false, scanlines: false, bloom: false, vignette: 0.55 },
  cinematic: { bpm: 92, grade: "contrast(1.14) saturate(1.06) brightness(.97)", display: "Oswald", letterbox: true, grain: 0.12, leaks: true, scanlines: false, bloom: false, vignette: 0.7 },
  hype: { bpm: 128, grade: "contrast(1.22) saturate(1.38)", display: "Anton", letterbox: false, grain: 0.1, leaks: true, scanlines: false, bloom: false, vignette: 0.5 },
  noir: { bpm: 84, grade: "grayscale(1) contrast(1.35) brightness(.95)", display: "Playfair Display", letterbox: true, grain: 0.18, leaks: false, scanlines: false, bloom: false, vignette: 0.8 },
  dreamy: { bpm: 88, grade: "saturate(1.12) brightness(1.05) contrast(.95)", display: "Fraunces", letterbox: false, grain: 0.08, leaks: true, scanlines: false, bloom: true, vignette: 0.45 },
  retro: { bpm: 112, grade: "saturate(1.3) contrast(1.08) sepia(.18) hue-rotate(-8deg)", display: "Archivo Black", letterbox: false, grain: 0.14, leaks: false, scanlines: true, bloom: false, vignette: 0.65 },
  editorial: { bpm: 96, grade: "contrast(1.06) saturate(.92)", display: "Playfair Display", letterbox: false, grain: 0.06, leaks: false, scanlines: false, bloom: false, vignette: 0.4 },
} as const;
export type LookId = keyof typeof LOOKS;
/** Weights each display family actually ships (Google Fonts rejects the whole request otherwise). */
const DISPLAY_WEIGHTS: Record<string, string> = { Oswald: ":wght@400;700", "Playfair Display": ":wght@400;700;900", Fraunces: ":wght@400;700;900" };
const lookOf = (p: Project) => LOOKS[(p.theme.look as LookId) ?? "clean"] ?? LOOKS.clean;

/** Film overlays for a look (above the picture, below nothing). Deterministic CSS only. */
function lookOverlay(p: Project, dur: string, index: number) {
  const L = lookOf(p);
  const parts: string[] = [];
  if (L.leaks)
    parts.push(`<div class="lr-leak" data-layout-ignore style="animation:lr-leak-${index % 2} ${dur}s ease-in-out both"></div>`);
  if (L.bloom) parts.push(`<div class="lr-bloom" data-layout-ignore></div>`);
  if (L.scanlines) parts.push(`<div class="lr-scan" data-layout-ignore></div>`);
  if (L.letterbox) parts.push(`<div class="lr-bar top" data-layout-ignore></div><div class="lr-bar bot" data-layout-ignore></div>`);
  return parts.join("");
}

/** Shared design system for every composition. */
function baseCss(p: Project, width: number, height: number) {
  const t = p.theme;
  const L = lookOf(p);
  const barH = Math.max(0, Math.round((height - width / 2.39) / 2));
  return `
:root{--bg:${t.background};--surface:${t.surface};--text:${t.text};--muted:${t.muted};--primary:${t.primary};--accent:${t.accent};
  --font:"${t.font}",system-ui,sans-serif;--mono:"${t.monoFont}",ui-monospace,Consolas,monospace;--ease:cubic-bezier(.16,1,.3,1);
  --display:${L.display ? `"${L.display}",` : ""}"${t.font}",system-ui,sans-serif}
h1,h2,.lr-display{font-family:var(--display)}
.lr-graded{position:absolute;inset:0;${L.grade !== "none" ? `filter:${L.grade}` : ""}}
.lr-leak{position:absolute;inset:-30%;pointer-events:none;mix-blend-mode:screen;opacity:.55;background:radial-gradient(40% 35% at 20% 30%,rgba(255,140,60,.55),transparent 70%),radial-gradient(35% 30% at 80% 70%,rgba(255,60,110,.35),transparent 70%)}
@keyframes lr-leak-0{0%{transform:translate(-12%,-6%) rotate(0);opacity:.15}45%{opacity:.6}100%{transform:translate(14%,8%) rotate(8deg);opacity:.25}}
@keyframes lr-leak-1{0%{transform:translate(12%,8%) rotate(4deg);opacity:.2}55%{opacity:.55}100%{transform:translate(-10%,-6%) rotate(-6deg);opacity:.2}}
.lr-bloom{position:absolute;inset:0;pointer-events:none;mix-blend-mode:screen;opacity:.22;background:radial-gradient(70% 60% at 50% 45%,rgba(255,240,220,.7),transparent 70%)}
.lr-scan{position:absolute;inset:0;pointer-events:none;opacity:.22;mix-blend-mode:multiply;background:repeating-linear-gradient(0deg,rgba(0,0,0,.55) 0 2px,transparent 2px 5px)}
.lr-bar{position:absolute;left:0;right:0;height:${barH}px;background:#000;z-index:50}
.lr-bar.top{top:0}.lr-bar.bot{bottom:0}
html,body{margin:0;background:#000}
#root{position:relative;width:${width}px;height:${height}px;overflow:hidden;background:var(--bg);color:var(--text);font-family:var(--font);-webkit-font-smoothing:antialiased}
.clip{position:absolute;inset:0}
.lr-scene{position:absolute;inset:0;overflow:hidden;background:var(--bg)}
.lr-bg{position:absolute;inset:-20%;pointer-events:none;--v:color-mix(in oklab,var(--primary) 45%,#0c4a6e);--deep:color-mix(in oklab,var(--primary) 30%,#000)}
.lr-blob{position:absolute;border-radius:50%;filter:blur(120px);opacity:.55}
.lr-grain{position:absolute;inset:0;pointer-events:none;opacity:${L.grain};mix-blend-mode:overlay;background-image:url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='240' height='240'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='3' stitchTiles='stitch' seed='4'/></filter><rect width='100%' height='100%' filter='url(%23n)'/></svg>")}
.lr-vignette{position:absolute;inset:0;pointer-events:none;background:radial-gradient(ellipse 85% 75% at 50% 50%,transparent 55%,rgba(0,0,0,${L.vignette}) 100%)}
.lr-beam{position:absolute;filter:blur(90px);border-radius:50%}
.lr-horizon{position:absolute;left:-10%;right:-10%;height:28%;filter:blur(70px);border-radius:50%}
.lr-gridlines{position:absolute;left:-20%;right:-20%;bottom:-10%;height:55%;opacity:.16;transform:perspective(900px) rotateX(62deg);transform-origin:50% 100%;
  background-image:linear-gradient(color-mix(in srgb,var(--accent) 60%,transparent) 1px,transparent 1px),linear-gradient(90deg,color-mix(in srgb,var(--accent) 60%,transparent) 1px,transparent 1px);background-size:120px 120px;
  -webkit-mask-image:linear-gradient(to top,#000 10%,transparent 85%);mask-image:linear-gradient(to top,#000 10%,transparent 85%)}
.lr-stage{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;padding:${Math.round(height * 0.06)}px ${Math.round(width * 0.05)}px;box-sizing:border-box}
.lr-col{display:flex;flex-direction:column;width:100%}
.lr-center{align-items:center;text-align:center}
.lr-eyebrow{font-size:28px;font-weight:700;letter-spacing:.18em;text-transform:uppercase;color:var(--accent);margin-bottom:28px}
.lr-h2{font-size:${width < height ? 64 : 72}px;font-weight:780;letter-spacing:-.03em;line-height:1.08;margin:0;max-width:86%;text-wrap:balance}
.lr-sub{font-size:${width < height ? 38 : 40}px;color:var(--muted);line-height:1.35;margin:30px 0 0;max-width:${width < height ? 88 : 64}%;text-wrap:balance}
.lr-grad{background:linear-gradient(120deg,var(--primary),var(--accent));-webkit-background-clip:text;background-clip:text;color:transparent}
.lr-in{animation:lr-rise .8s var(--ease) both;animation-delay:var(--d,0s)}
.lr-pop{animation:lr-pop .7s var(--ease) both;animation-delay:var(--d,0s)}
.lr-grow{transform-origin:left;animation:lr-sweep .7s var(--ease) both;animation-delay:var(--d,0s)}
.lr-growy{transform-origin:bottom;animation:lr-growy .7s var(--ease) both;animation-delay:var(--d,0s)}
@keyframes lr-rise{from{opacity:0;transform:translateY(42px);filter:blur(10px)}to{opacity:1;transform:none;filter:blur(0)}}
@keyframes lr-pop{from{opacity:0;transform:scale(.86) translateY(20px)}to{opacity:1;transform:none}}
@keyframes lr-sweep{from{transform:scaleX(0)}to{transform:scaleX(1)}}
@keyframes lr-growy{from{transform:scaleY(0)}to{transform:scaleY(1)}}
@keyframes lr-type{from{clip-path:inset(0 100% 0 0)}to{clip-path:inset(0 0 0 0)}}
@keyframes lr-xin{from{opacity:0}to{opacity:1}}
@keyframes lr-in-left{from{transform:translateX(100%)}to{transform:none}}
@keyframes lr-out-left{from{transform:none}to{transform:translateX(-100%)}}
@keyframes lr-in-up{from{transform:translateY(100%)}to{transform:none}}
@keyframes lr-out-up{from{transform:none}to{transform:translateY(-100%)}}
@keyframes lr-in-zoom{from{opacity:0;transform:scale(1.25)}to{opacity:1;transform:none}}
@keyframes lr-out-zoom{from{transform:none}to{transform:scale(1.25)}}
@keyframes lr-in-black{0%,50%{opacity:0}100%{opacity:1}}
@keyframes lr-in-right{from{transform:translateX(-100%)}to{transform:none}}
@keyframes lr-out-right{from{transform:none}to{transform:translateX(100%)}}
@keyframes lr-in-flash{0%{opacity:0;filter:brightness(4)}60%{opacity:1;filter:brightness(2.2)}100%{opacity:1;filter:none}}
@keyframes lr-out-black{0%{opacity:1}50%,100%{opacity:0}}
.lr-push{width:100%;height:100%;display:flex;align-items:center;justify-content:center;transform-origin:50% 50%}
@keyframes lr-push{from{transform:scale(1)}to{transform:scale(1.045)}}
@keyframes lr-blur-in{from{transform:scale(.955);filter:blur(16px)}to{transform:none;filter:blur(0)}}
@keyframes lr-blur-out{from{transform:none;filter:blur(0)}to{transform:scale(1.06);filter:blur(18px)}}
@keyframes lr-settle{from{transform:scale(.985);filter:blur(4px)}to{transform:scale(1);filter:blur(0)}}
@keyframes lr-out{from{opacity:1;transform:none;filter:blur(0)}to{opacity:0;transform:scale(.97);filter:blur(8px)}}
@keyframes lr-drift-a{from{transform:translate(0,0) scale(1)}to{transform:translate(9%,7%) scale(1.18)}}
@keyframes lr-drift-b{from{transform:translate(0,0) scale(1.1)}to{transform:translate(-8%,-6%) scale(.92)}}
@keyframes lr-orbit-1{0%{transform:translate(0,0)}50%{transform:translate(12%,8%)}100%{transform:translate(4%,16%)}}
@keyframes lr-orbit-2{0%{transform:translate(0,0)}50%{transform:translate(-10%,10%)}100%{transform:translate(-16%,2%)}}
@keyframes lr-orbit-3{0%{transform:translate(0,0) scale(1)}100%{transform:translate(6%,-12%) scale(1.25)}}
@keyframes lr-sweep-beam{from{transform:translateX(-18%) rotate(-8deg)}to{transform:translateX(18%) rotate(8deg)}}
@keyframes lr-rise-horizon{from{transform:translateY(8%) scaleX(.9)}to{transform:translateY(-6%) scaleX(1.05)}}
@keyframes lr-hue{from{filter:hue-rotate(-14deg) saturate(1)}to{filter:hue-rotate(16deg) saturate(1.15)}}
@keyframes lr-grid-move{from{background-position:0 0,0 0}to{background-position:0 240px,0 0}}
`;
}

/**
 * Backgrounds rotate between four compositions so consecutive scenes never look identical, and each
 * one moves and slowly shifts hue over the scene. Grain avoids gradient banding; a vignette focuses the eye.
 */
function backgroundHtml(variant: number, dur: string, glow: number) {
  const g = glow.toFixed(2);
  const g2 = (glow * 0.7).toFixed(2);
  const hue = `animation:lr-hue ${dur}s linear both`;
  const layers = [
    // 0 aurora: two large soft fields drifting diagonally
    `<div class="lr-blob" style="width:60%;height:65%;left:-8%;top:-12%;background:var(--primary);opacity:${g};animation:lr-drift-a ${dur}s ease-in-out both"></div>
     <div class="lr-blob" style="width:55%;height:60%;right:-10%;bottom:-14%;background:var(--v);opacity:${g2};animation:lr-drift-b ${dur}s ease-in-out both"></div>`,
    // 1 spotlight: a beam sweeping from above, warm floor glow
    `<div class="lr-beam" style="width:46%;height:95%;left:27%;top:-35%;background:radial-gradient(closest-side,var(--primary),transparent);opacity:${g};animation:lr-sweep-beam ${dur}s ease-in-out both"></div>
     <div class="lr-blob" style="width:70%;height:30%;left:15%;bottom:-6%;background:var(--accent);opacity:${(glow * 0.35).toFixed(2)};filter:blur(110px)"></div>`,
    // 2 mesh: three hues orbiting
    `<div class="lr-blob" style="width:42%;height:48%;left:2%;top:8%;background:var(--primary);opacity:${g};animation:lr-orbit-1 ${dur}s ease-in-out both"></div>
     <div class="lr-blob" style="width:40%;height:46%;right:4%;top:18%;background:var(--v);opacity:${g2};animation:lr-orbit-2 ${dur}s ease-in-out both"></div>
     <div class="lr-blob" style="width:36%;height:40%;left:34%;bottom:0%;background:var(--accent);opacity:${(glow * 0.45).toFixed(2)};animation:lr-orbit-3 ${dur}s ease-in-out both"></div>`,
    // 3 horizon: glowing horizon band rising over a faint moving grid
    `<div class="lr-gridlines" style="animation:lr-grid-move ${dur}s linear both"></div>
     <div class="lr-horizon" style="top:68%;height:18%;background:linear-gradient(90deg,var(--deep),var(--v),var(--primary),var(--deep));opacity:${(glow * 0.55).toFixed(2)};animation:lr-rise-horizon ${dur}s ease-in-out both"></div>`,
  ];
  return `<div class="lr-bg" data-layout-ignore style="${hue}">${layers[variant % layers.length]}</div>
  <div class="lr-vignette" data-layout-ignore></div><div class="lr-grain" data-layout-ignore></div>`;
}

/** Prefix every non-at-rule selector with `#sceneId`, keep @keyframes/@property global. */
function scopeCss(css: string, scope: string): string {
  const out: string[] = [];
  let i = 0;
  while (i < css.length) {
    const open = css.indexOf("{", i);
    if (open < 0) break;
    const selector = css.slice(i, open).trim();
    let depth = 1;
    let j = open + 1;
    while (j < css.length && depth > 0) {
      if (css[j] === "{") depth++;
      else if (css[j] === "}") depth--;
      j++;
    }
    const body = css.slice(open, j);
    if (selector.startsWith("@")) out.push(selector + body);
    else if (selector) out.push(selector.split(",").map((s) => `${scope} ${s.trim()}`).join(",") + body);
    i = j;
  }
  return out.join("\n");
}

export interface SceneFragment {
  html: string;
  css: string;
}

export interface SceneOpts {
  start: number;
  isLast: boolean;
  /** Length of the incoming transition (film doc only; per-scene renders get transitions from ffmpeg xfade). */
  T: number;
  /** Length of the outgoing transition (into the next scene). */
  outSec?: number;
  /** How this scene enters / how the next scene enters (drives the outgoing half of slides). */
  inT: TransitionId | null;
  outT: TransitionId | null;
  /** Fade/blur the content out at the end. Off when a transition carries the cut. */
  exit: boolean;
  z: number;
  /** Scene index in the film: picks the background composition. */
  index: number;
  /**
   * Blur-dissolve halves, baked into the scene itself (so standalone renders and the preview match):
   * the incoming scene settles out of soft focus, the outgoing one drifts forward and defocuses.
   */
  blurIn: boolean;
  blurOut: boolean;
  blurSec: number;
}

/** CSS approximations of the ffmpeg xfade transitions, for the live preview (others cross-fade). */
const IN_ANIM: Partial<Record<TransitionId, string>> = {
  blur: "lr-xin",
  fade: "lr-xin",
  swoosh: "lr-in-left",
  "whip-left": "lr-in-left",
  "whip-right": "lr-in-right",
  "whip-up": "lr-in-up",
  cover: "lr-in-left",
  zoom: "lr-in-zoom",
  "fade-black": "lr-in-black",
  flash: "lr-in-flash",
  cut: "lr-xin",
};
const OUT_ANIM: Partial<Record<TransitionId, string>> = {
  swoosh: "lr-out-left",
  "whip-left": "lr-out-left",
  "whip-right": "lr-out-right",
  "whip-up": "lr-out-up",
  zoom: "lr-out-zoom",
  "fade-black": "lr-out-black",
};

/** Length of the transition into scene i (0 for the first scene; `base` is the dissolve length, 0 = all cuts). */
export function transitionInSec(project: Project, i: number, base: number): number {
  if (i <= 0 || base <= 0) return 0;
  const t = TRANSITIONS[project.scenes[i].transition] ?? TRANSITIONS.blur;
  return t.sec ?? base;
}

/** Words of the narration with times in *scene* seconds (for syncing visuals to the voice). */
function speechTimes(scene: Scene): Array<{ word: string; start: number; end: number }> {
  return (scene.audio?.words ?? []).map((w) => ({ word: w.word, start: w.start + VO_OFFSET, end: w.end + VO_OFFSET }));
}

export function renderScene(project: Project, scene: Scene, o: SceneOpts, assetUrl: (id: string) => string | null): SceneFragment {
  const { start, isLast } = o;
  const { width, height } = ASPECT_SIZE[project.aspect];
  const block = getBlock(scene.block);
  const ctx: RenderCtx = {
    sceneId: scene.id,
    start,
    width,
    height,
    duration: scene.duration,
    theme: project.theme,
    portrait: height > width,
    assetUrl,
    assetCredit: (id) => project.assets.find((a) => a.id === id)?.credit ?? "",
    assetSize: (id) => {
      const a = project.assets.find((x) => x.id === id);
      return a?.width && a?.height ? { width: a.width, height: a.height } : null;
    },
    isLast,
    speech: speechTimes(scene),
    spokenUntil: scene.audio ? VO_OFFSET + scene.audio.duration : 0,
    outSec: o.outSec ?? 0,
  };
  const r = block.render(scene.props as any, ctx);
  const sid = `sc-${scene.id}`;
  const exitAt = Math.max(0.5, scene.duration - (isLast ? 0.8 : 0.45));
  const dur = scene.duration.toFixed(2);
  const glow = project.theme.glow;
  // Entrances: blur-settle when a blur dissolve brings the scene in, otherwise a gentle camera settle.
  // Manim clips are framed edge to edge on purpose: no settle/push zoom on them (it cropped labels near the edge).
  const framed = scene.block === "animation";
  const stageAnims = framed ? [] : [o.blurIn ? `lr-blur-in ${(o.blurSec + 0.5).toFixed(2)}s cubic-bezier(.16,1,.3,1) 0s both` : "lr-settle 1.4s cubic-bezier(.16,1,.3,1) 0s both"];
  // A film ends by fading to black (fading the stage out would reveal the theme-colored background instead).
  const filmEnd = isLast && project.audioStyle === "film";
  if (o.blurOut) stageAnims.push(`lr-blur-out ${o.blurSec.toFixed(2)}s cubic-bezier(.55,0,.8,.4) ${(scene.duration - o.blurSec).toFixed(3)}s forwards`);
  else if (o.exit && !filmEnd) stageAnims.push(`lr-out ${isLast ? 0.8 : 0.45}s ease-in ${exitAt.toFixed(2)}s forwards`);
  const secAnims: string[] = [];
  const ease = "cubic-bezier(.7,0,.3,1)";
  if (o.T > 0 && o.inT) secAnims.push(`${IN_ANIM[o.inT] ?? "lr-xin"} ${o.T.toFixed(2)}s ${o.inT === "fade" ? "linear" : ease} 0s both`);
  if ((o.outSec ?? 0) > 0 && o.outT && OUT_ANIM[o.outT])
    secAnims.push(`${OUT_ANIM[o.outT]} ${o.outSec!.toFixed(2)}s ${ease} ${(scene.duration - o.outSec!).toFixed(3)}s forwards`);
  const sectionStyle = [`z-index:${o.z}`, secAnims.length ? `animation:${secAnims.join(",")}` : ""].filter(Boolean).join(";");
  const html = `<section id="${sid}" class="clip lr-scene" style="${sectionStyle}" data-start="${start.toFixed(3)}" data-duration="${scene.duration.toFixed(3)}" data-track-index="1" data-label="${esc(block.name)}">
  <div class="lr-graded">
  ${backgroundHtml(o.index, dur, glow)}
  <div class="lr-stage" style="${stageAnims.length ? `animation:${stageAnims.join(",")}` : ""}"><div class="lr-push" style="${framed ? "" : `animation:lr-push ${dur}s linear 0s both`}">${r.html}</div></div>
  </div>
  ${lookOverlay(project, dur, o.index)}
  ${filmEnd ? `<div data-layout-ignore style="position:absolute;inset:0;background:#000;z-index:50;animation:lr-xin .9s ease-in ${Math.max(0.5, scene.duration - 0.9).toFixed(2)}s both"></div>` : ""}
</section>`;
  return { html, css: scopeCss(r.css, `#${sid}`) };
}

function doc(project: Project, body: string, css: string, duration: number, opts: { fps: number; runtimeSrc?: string }) {
  const { width, height } = ASPECT_SIZE[project.aspect];
  const display = lookOf(project).display;
  const fonts = [
    ...[project.theme.font, project.theme.monoFont].map((f) => `family=${encodeURIComponent(f).replace(/%20/g, "+")}:wght@400;500;600;700;800`),
    ...(display ? [`family=${encodeURIComponent(display).replace(/%20/g, "+")}${DISPLAY_WEIGHTS[display] ?? ""}`] : []),
  ].join("&");
  return `<!doctype html>
<html lang="en"><head><meta charset="UTF-8"/>
<meta name="viewport" content="width=${width}, height=${height}"/>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?${fonts}&display=block"/>
<style>${baseCss(project, width, height)}
${css}</style>
${opts.runtimeSrc ? `<script src="${opts.runtimeSrc}"></script>` : ""}
</head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="${duration.toFixed(3)}" data-width="${width}" data-height="${height}" data-fps="${opts.fps}" data-no-timeline>
${body}
</div>
</body></html>`;
}

/** Delay between a scene's start and its narration. */
export const VO_OFFSET = 0.15;

/**
 * Scene start times. With a cross-fade of T seconds, scene i+1 starts T before scene i ends,
 * so the film is sum(durations) - (n-1)*T long. The preview and the ffmpeg export share this.
 */
export function filmTimeline(project: Project, transitionSec: number) {
  let t = 0;
  return project.scenes.map((s, i) => {
    const start = i === 0 ? 0 : t - transitionInSec(project, i, transitionSec);
    t = start + s.duration;
    return { id: s.id, start, end: start + s.duration };
  });
}

/** Whole film, with narration audio, for the in-app player and for full renders. */
export function buildFilmDoc(
  project: Project,
  opts: {
    fps: number;
    transitionSec: number;
    runtimeSrc?: string;
    assetUrl: (id: string) => string | null;
    audioUrl: (file: string) => string;
    /** URL of the whoosh sound placed at swoosh/zoom cuts, if any. */
    whooshUrl?: string;
    /** URL of the music bed (preview only; the export mixes it with ducking). */
    musicUrl?: string;
    /** Sound-design cues for the preview (film-style projects). */
    sfx?: Array<{ url: string; at: number; dur: number; gain: number }>;
  },
) {
  const T = opts.transitionSec;
  const tl = filmTimeline(project, T);
  const parts: string[] = [];
  const css: string[] = [];
  project.scenes.forEach((s, i) => {
    const isLast = i === project.scenes.length - 1;
    const next = project.scenes[i + 1];
    const f = renderScene(
      project,
      s,
      {
        start: tl[i].start,
        isLast,
        T: transitionInSec(project, i, T),
        outSec: next ? transitionInSec(project, i + 1, T) : 0,
        inT: i > 0 ? s.transition : null,
        outT: next ? next.transition : null,
        exit: T === 0 || isLast,
        z: i + 1,
        index: i,
        ...blurFlags(project, i, T),
      },
      opts.assetUrl,
    );
    parts.push(f.html);
    css.push(f.css);
    for (const w of whooshCues(project, T).filter((c) => c.sceneIndex === i)) {
      if (opts.whooshUrl)
        parts.push(`<audio id="sfx-${s.id}" src="${opts.whooshUrl}" data-start="${w.at.toFixed(3)}" data-duration="${WHOOSH_SEC}" data-volume="0.8" data-track-index="11"></audio>`);
    }
    if (s.audio) {
      const len = s.voSpill ? s.audio.duration : Math.min(s.audio.duration, s.duration);
      parts.push(
        `<audio id="vo-${s.id}" src="${opts.audioUrl(s.audio.file)}" data-start="${(tl[i].start + VO_OFFSET).toFixed(3)}" data-duration="${len.toFixed(3)}" data-track-index="10"></audio>`,
      );
    }
  });
  const duration = tl.length ? tl[tl.length - 1].end : 0;
  (opts.sfx ?? []).forEach((c, k) =>
    parts.push(`<audio id="fx-${k}" src="${c.url}" data-start="${c.at.toFixed(3)}" data-duration="${c.dur.toFixed(3)}" data-volume="${c.gain.toFixed(2)}" data-track-index="${13 + (k % 6)}"></audio>`),
  );
  if (opts.musicUrl)
    parts.push(`<audio id="music" src="${opts.musicUrl}" data-start="0" data-duration="${duration.toFixed(3)}" data-volume="0.35" data-track-index="12"></audio>`);
  return { html: doc(project, parts.join("\n"), css.join("\n"), duration, opts), duration };
}

function blurFlags(project: Project, i: number, T: number) {
  const s = project.scenes[i];
  const next = project.scenes[i + 1];
  return { blurIn: T > 0 && i > 0 && s.transition === "blur", blurOut: T > 0 && !!next && next.transition === "blur", blurSec: T };
}

/** One scene, visuals only, starting at t=0. Used for cached per-scene renders (ffmpeg adds the cross-fade). */
export function buildSceneDoc(
  project: Project,
  index: number,
  opts: { fps: number; transitionSec: number; assetUrl: (id: string) => string | null },
) {
  const scene = project.scenes[index];
  const isLast = index === project.scenes.length - 1;
  const f = renderScene(
    project,
    scene,
    {
      start: 0,
      isLast,
      T: 0,
      outSec: index + 1 < project.scenes.length ? transitionInSec(project, index + 1, opts.transitionSec) : 0,
      inT: null,
      outT: null,
      exit: opts.transitionSec === 0 || isLast,
      z: 1,
      index,
      ...blurFlags(project, index, opts.transitionSec),
    },
    opts.assetUrl,
  );
  return doc(project, f.html, f.css, scene.duration, { fps: opts.fps });
}

export const WHOOSH_SEC = 0.75;

/** Whoosh sound cues: one per swoosh/zoom cut, peaking mid-transition. Shared by preview and export. */
export function whooshCues(project: Project, T: number) {
  if (T <= 0) return [];
  const tl = filmTimeline(project, T);
  return project.scenes
    .map((s, i) => ({ s, i }))
    .filter(({ s, i }) => i > 0 && TRANSITIONS[s.transition].sfx)
    .map(({ i }) => ({ sceneIndex: i, at: Math.max(0, tl[i].start + transitionInSec(project, i, T) / 2 - WHOOSH_SEC / 2) }));
}
