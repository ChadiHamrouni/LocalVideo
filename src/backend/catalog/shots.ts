import { z } from "zod";
import type { BlockDef, RenderCtx, Rendered } from "./blocks.js";

/**
 * Shot templates for cinematic, music-cut edits: short full-bleed shots with a real camera
 * vocabulary, full-screen kinetic typography, and multi-image collages. A film is many of these
 * (0.5-3 s each), cut on the beat, instead of one slide per idea.
 *
 * All motion is CSS keyframes (deterministic, seekable by HyperFrames). Keyframe names that depend
 * on per-shot values carry the scene id; shared ones are identical everywhere.
 */

const esc = (s: unknown) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const wordsOf = (s: string) => s.trim().split(/\s+/).filter(Boolean);
const f2 = (n: number) => n.toFixed(2);
const shot = <S extends z.ZodTypeAny>(b: BlockDef<S>) => b as unknown as BlockDef;

/** The stage pads content into a safe area; full-bleed layers bleed out by that padding. */
const bleed = (c: RenderCtx) => `position:absolute;inset:-${Math.round(c.height * 0.06)}px -${Math.round(c.width * 0.05)}px;overflow:hidden`;

const isVideoUrl = (u: string) => /\.(mp4|webm|mov)$/i.test(u);

/** One media element (image or video clip) that fills its box. Clips start `from` seconds in, at `rate` speed. */
function media(c: RenderCtx, id: string, cls: string, key: string, from = 0, rate = 1): string {
  const url = id && id !== "none" ? c.assetUrl(id) : null;
  if (!url) return `<div class="${cls} sh-none"></div>`;
  if (isVideoUrl(url))
    return `<video id="v-${c.sceneId}-${key}" class="${cls}" src="${esc(url)}" muted playsinline data-start="${c.start.toFixed(3)}" data-duration="${c.duration.toFixed(3)}" data-media-start="${from.toFixed(2)}" data-playback-rate="${rate}" data-track-index="2"></video>`;
  return `<img class="${cls}" src="${esc(url)}" alt=""/>`;
}

// ---------------------------------------------------------------- camera vocabulary
export const CAMERAS = [
  "dolly-in", "dolly-out", "crash-zoom", "whip-in", "orbit", "dutch", "handheld",
  "rack-focus", "truck-left", "truck-right", "crane-up", "speed-ramp", "push-through",
] as const;

function handheldKf(seed: number): string {
  // Deterministic "operator" shake: layered sines, small rotation, constant slight zoom.
  const stops: string[] = [];
  for (let i = 0; i <= 20; i++) {
    const t = i / 20;
    const x = Math.sin(t * 17 + seed) * 1.3 + Math.sin(t * 41 + seed * 2) * 0.65;
    const y = Math.cos(t * 13 + seed) * 1.0 + Math.sin(t * 37 + seed) * 0.5;
    const r = Math.sin(t * 9 + seed * 3) * 0.85;
    stops.push(`${(t * 100).toFixed(0)}%{transform:scale(${(1.18 + t * 0.1).toFixed(3)}) translate(${x.toFixed(2)}%,${y.toFixed(2)}%) rotate(${r.toFixed(2)}deg)}`);
  }
  return stops.join("");
}

function cameraKf(cam: string, seed: number): { kf: string; ease: string } {
  const out = "cubic-bezier(.45,0,.2,1)";
  const expo = "cubic-bezier(.16,1,.3,1)";
  // Moves are ~1.4x what a slow corporate push would be: on 1-2 s cuts anything smaller reads as a still.
  const table: Record<string, { kf: string; ease: string }> = {
    "dolly-in": { kf: "from{transform:scale(1.0)}to{transform:scale(1.36)}", ease: out },
    "dolly-out": { kf: "from{transform:scale(1.42)}to{transform:scale(1.04)}", ease: out },
    "crash-zoom": { kf: "0%{transform:scale(1)}14%{transform:scale(1.6)}100%{transform:scale(1.72)}", ease: "linear" },
    "whip-in": { kf: "0%{transform:translateX(-36%) scale(1.25);filter:blur(26px)}22%{transform:translateX(0) scale(1.25);filter:blur(0)}100%{transform:translateX(0) scale(1.42);filter:blur(0)}", ease: "linear" },
    orbit: { kf: "from{transform:perspective(1300px) rotateY(-22deg) scale(1.44)}to{transform:perspective(1300px) rotateY(18deg) scale(1.44)}", ease: out },
    dutch: { kf: "from{transform:rotate(-11deg) scale(1.42)}to{transform:rotate(-3deg) scale(1.6)}", ease: out },
    handheld: { kf: handheldKf(seed), ease: "linear" },
    "rack-focus": { kf: "0%{transform:scale(1.06);filter:blur(18px)}36%{filter:blur(0)}100%{transform:scale(1.3);filter:blur(0)}", ease: out },
    "truck-left": { kf: "from{transform:scale(1.3) translateX(10%)}to{transform:scale(1.3) translateX(-10%)}", ease: out },
    "truck-right": { kf: "from{transform:scale(1.3) translateX(-10%)}to{transform:scale(1.3) translateX(10%)}", ease: out },
    "crane-up": { kf: "from{transform:scale(1.3) translateY(10%)}to{transform:scale(1.3) translateY(-10%)}", ease: out },
    "speed-ramp": { kf: "0%{transform:scale(1.0);filter:blur(0)}55%{transform:scale(1.12);filter:blur(0)}100%{transform:scale(1.75);filter:blur(5px)}", ease: "cubic-bezier(.75,0,.9,.55)" },
    "push-through": { kf: "0%{transform:scale(1.04);filter:blur(0)}68%{transform:scale(1.4);filter:blur(0)}100%{transform:scale(2.3);filter:blur(16px)}", ease: "cubic-bezier(.6,0,.9,.5)" },
  };
  const t = table[cam] ?? table["dolly-in"];
  // crash-zoom's punch needs an expo curve on the first part only: approximated with linear stops above.
  return { kf: t.kf, ease: cam === "crash-zoom" ? expo : t.ease };
}

// ---------------------------------------------------------------- shot
export const TEXT_STYLES = ["none", "slam", "lower", "corner", "outline", "split"] as const;

const shotBlock = shot({
  id: "shot",
  name: "Cinematic shot",
  description: "A full-screen photo or video clip with a strong camera move (crash zoom, whip, orbit, handheld...) and optional bold text. The building block of fast, music-cut edits.",
  purposes: ["hook", "problem", "reveal", "feature", "demo", "proof", "cta"],
  schema: z.object({
    asset: z.string().describe("image or video asset id"),
    camera: z.enum(CAMERAS).describe("camera move"),
    text: z.string().max(48).describe("on-screen words (0-6 words), may be empty"),
    textStyle: z.enum(TEXT_STYLES).describe("how the text appears"),
    focus: z.enum(["center", "left", "right", "top", "bottom"]).describe("which part of the image to keep in frame"),
    start: z.number().min(0).max(600).default(0).describe("for video clips: seconds into the clip to start from"),
    speed: z.enum(["slow", "normal", "fast"]).default("normal").describe("for video clips: slow motion, real time or sped up"),
  }),
  minDuration: () => 0.5,
  render: (p, c): Rendered => {
    const seed = [...c.sceneId].reduce((a, ch) => a + ch.charCodeAt(0), 0) % 97;
    const kfName = `shc-${c.sceneId}`;
    const cam = cameraKf(p.camera, seed);
    const D = c.duration + 0.3;
    const text = (p.textStyle === "none" ? "" : p.text || "").trim();
    const ws = wordsOf(text);
    const big = Math.round(Math.min(c.portrait ? 170 : 230, (c.portrait ? 1500 : 2600) / Math.max(4, text.length)));
    let overlay = "";
    let scrim = "";
    if (text) {
      if (p.textStyle === "slam") {
        overlay = `<div class="sh-slam" style="font-size:${big}px">${esc(text)}</div>`;
        scrim = "radial-gradient(ellipse 70% 55% at 50% 50%,rgba(0,0,0,.45),transparent 75%)";
      } else if (p.textStyle === "lower") {
        overlay = `<div class="sh-lower">${ws.map((w, i) => `<span style="animation-delay:${f2(0.12 + i * 0.07)}s">${esc(w)}</span>`).join(" ")}</div>`;
        scrim = "linear-gradient(12deg,rgba(0,0,0,.72),rgba(0,0,0,.25) 40%,transparent 65%)";
      } else if (p.textStyle === "corner") {
        overlay = `<div class="sh-corner"><i></i><span>${esc(text)}</span></div>`;
        scrim = "linear-gradient(160deg,rgba(0,0,0,.55),transparent 40%)";
      } else if (p.textStyle === "outline") {
        overlay = `<div class="sh-outline" style="font-size:${Math.round(big * 1.35)}px">${esc(text)}</div>`;
        scrim = "linear-gradient(rgba(0,0,0,.18),rgba(0,0,0,.18))";
      } else if (p.textStyle === "split") {
        const half = Math.ceil(ws.length / 2);
        overlay = `<div class="sh-split a">${esc(ws.slice(0, half).join(" "))}</div><div class="sh-split b">${esc(ws.slice(half).join(" "))}</div>`;
        scrim = "linear-gradient(135deg,rgba(0,0,0,.55),transparent 35%,transparent 65%,rgba(0,0,0,.55))";
      }
    }
    const pos = { center: "50% 50%", left: "20% 50%", right: "80% 50%", top: "50% 20%", bottom: "50% 80%" }[p.focus as string] ?? "50% 50%";
    // Words leave before the next transition starts, so a dissolve or whip never drags them over the next shot.
    const outSec = c.outSec ?? 0;
    const txtOut = text && outSec > 0.1 ? `animation:sh-txt-out .2s ease-in ${f2(Math.max(0.3, c.duration - outSec - 0.2))}s forwards` : "";
    return {
      html: `<div class="sh">
        <div class="sh-cam">${media(c, p.asset, "sh-media", "a", p.start ?? 0, { slow: 0.5, normal: 1, fast: 1.6 }[p.speed as string] ?? 1)}</div>
        ${text ? `<div class="sh-txt" style="${txtOut}">${scrim ? `<div class="sh-scrim" style="background:${scrim}"></div>` : ""}${overlay}</div>` : ""}
      </div>`,
      css: `.sh{${bleed(c)};background:#000}
        .sh-txt{position:absolute;inset:0;pointer-events:none}
        @keyframes sh-txt-out{to{opacity:0}}
        .sh-cam{position:absolute;inset:0;animation:${kfName} ${f2(D)}s ${cam.ease} both;will-change:transform}
        @keyframes ${kfName}{${cam.kf}}
        .sh-media{width:100%;height:100%;object-fit:cover;object-position:${pos};display:block}
        .sh-none{position:absolute;inset:0;background:radial-gradient(120% 90% at 30% 20%,color-mix(in srgb,var(--primary) 40%,#000),#000)}
        .sh-scrim{position:absolute;inset:0;pointer-events:none}
        .sh-slam{position:absolute;inset:0;display:grid;place-items:center;text-align:center;padding:0 6%;font-family:var(--display);font-weight:900;line-height:.92;letter-spacing:-.035em;text-transform:uppercase;text-wrap:balance;color:#fff;text-shadow:0 8px 60px rgba(0,0,0,.45);animation:sh-slam .55s cubic-bezier(.2,1.35,.35,1) .1s both}
        @keyframes sh-slam{from{opacity:0;transform:scale(2.3);filter:blur(16px)}to{opacity:1;transform:none;filter:blur(0)}}
        .sh-lower{position:absolute;left:7%;right:28%;bottom:13%;font-family:var(--display);font-size:${c.portrait ? 78 : 104}px;font-weight:800;line-height:1;letter-spacing:-.03em;color:#fff;text-wrap:balance}
        .sh-lower span{display:inline-block;animation:sh-up .6s cubic-bezier(.16,1,.3,1) both}
        @keyframes sh-up{from{opacity:0;transform:translateY(60%);filter:blur(8px)}to{opacity:1;transform:none;filter:blur(0)}}
        .sh-corner{position:absolute;left:6%;top:9%;display:flex;align-items:center;gap:22px;font-size:${c.portrait ? 30 : 34}px;font-weight:700;letter-spacing:.32em;text-transform:uppercase;color:#fff}
        .sh-corner i{display:block;height:2px;width:90px;background:var(--accent);transform-origin:left;animation:sh-line .6s cubic-bezier(.16,1,.3,1) .1s both}
        .sh-corner span{animation:sh-fade .5s ease .3s both}
        @keyframes sh-line{from{transform:scaleX(0)}to{transform:scaleX(1)}}
        @keyframes sh-fade{from{opacity:0;letter-spacing:.5em}to{opacity:1}}
        .sh-outline{position:absolute;left:0;right:0;top:50%;translate:0 -50%;white-space:nowrap;text-align:center;font-family:var(--display);font-weight:900;text-transform:uppercase;letter-spacing:-.02em;line-height:1;color:transparent;-webkit-text-stroke:3px rgba(255,255,255,.9);animation:sh-drift-${c.sceneId} ${f2(D)}s linear both}
        @keyframes sh-drift-${c.sceneId}{from{transform:translateX(8%)}to{transform:translateX(-8%)}}
        .sh-split{position:absolute;font-family:var(--display);font-size:${c.portrait ? 96 : 128}px;font-weight:900;text-transform:uppercase;letter-spacing:-.03em;line-height:.95;color:#fff}
        .sh-split.a{left:6%;top:10%;animation:sh-from-left .7s cubic-bezier(.16,1,.3,1) .05s both}
        .sh-split.b{right:6%;bottom:10%;text-align:right;color:var(--accent);animation:sh-from-right .7s cubic-bezier(.16,1,.3,1) .18s both}
        @keyframes sh-from-left{from{opacity:0;transform:translateX(-30%)}to{opacity:1;transform:none}}
        @keyframes sh-from-right{from{opacity:0;transform:translateX(30%)}to{opacity:1;transform:none}}`,
    };
  },
  example: {
    message: "Open on the product in motion",
    props: { asset: "asset_example", camera: "crash-zoom", text: "Built different.", textStyle: "slam", focus: "center", start: 0, speed: "normal" },
    narration: "",
  },
});

// ---------------------------------------------------------------- kinetic typography
export const TYPE_STYLES = ["slam", "stack", "mask", "outline", "marquee", "glitch", "title"] as const;

const typeBlock = shot({
  id: "type",
  name: "Kinetic type",
  description: "Full-screen animated typography (word slams, stacked lines, image-filled letters, marquee rows, glitch). For punchy lines between shots.",
  purposes: ["hook", "problem", "reveal", "feature", "proof", "cta"],
  schema: z.object({
    text: z.string().min(1).max(60).describe("2-6 punchy words"),
    style: z.enum(TYPE_STYLES).describe("typography animation"),
    asset: z.string().describe('image asset id used as backdrop or letter fill, or "none"'),
  }),
  minDuration: (p) => (p.style === "slam" ? 0.35 * wordsOf(p.text).length + 0.5 : 1),
  render: (p, c): Rendered => {
    const ws = wordsOf(p.text);
    const D = c.duration;
    const url = p.asset && p.asset !== "none" ? c.assetUrl(p.asset) : null;
    const W = c.portrait ? 1 : 1.35;
    const back = url && p.style !== "mask" ? `<div class="kt-back${p.style === "title" ? " hero" : ""}">${media(c, p.asset, "kt-back-m", "bk")}</div>` : "";
    let body = "";
    let css = "";
    if (p.style === "title") {
      // End card: the name, big and centred, white, tracking in over the darkened hero shot; a thin rule in the
      // theme color draws under it.
      const longest = Math.max(5, ...ws.map((w) => w.length));
      const size = Math.round(Math.min(c.portrait ? 190 : 250, (c.portrait ? 1400 : 2300) / longest));
      body = `<div class="kt-title"><div class="kt-title-t" style="font-size:${size}px">${esc(p.text)}</div><i class="kt-title-rule"></i></div>`;
      css = `.kt-title{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:${Math.round(size * 0.22)}px;padding:0 6%;text-align:center}
        .kt-title-t{font-family:var(--display);font-weight:900;text-transform:uppercase;line-height:.9;color:#fff;text-wrap:balance;text-shadow:0 10px 80px rgba(0,0,0,.55);animation:kt-title-in 1.2s cubic-bezier(.16,1,.3,1) .12s both}
        .kt-title-rule{display:block;height:4px;width:${c.portrait ? 30 : 18}%;background:var(--primary);transform-origin:50% 50%;animation:kt-title-rule .9s cubic-bezier(.16,1,.3,1) .55s both}
        @keyframes kt-title-in{from{opacity:0;letter-spacing:.22em;filter:blur(14px);transform:scale(1.06)}to{opacity:1;letter-spacing:.01em;filter:blur(0);transform:none}}
        @keyframes kt-title-rule{from{transform:scaleX(0)}to{transform:scaleX(1)}}`;
    } else if (p.style === "slam") {
      const step = Math.max(0.28, (D - 0.4) / ws.length);
      body = ws
        .map((w, i) => {
          const at = 0.08 + i * step;
          const anims = [`kt-slam .38s cubic-bezier(.2,1.4,.35,1) ${f2(at)}s both`];
          if (i < ws.length - 1) anims.push(`kt-off .01s linear ${f2(at + step)}s forwards`);
          const size = Math.round(Math.min(360 * W, (1900 * W) / Math.max(3, w.length)));
          return `<div class="kt-word${i === ws.length - 1 ? " last" : ""}" style="font-size:${size}px;animation:${anims.join(",")}">${esc(w)}</div>`;
        })
        .join("");
      css = `.kt-word{position:absolute;inset:0;display:grid;place-items:center;font-family:var(--display);font-weight:900;text-transform:uppercase;letter-spacing:-.04em;line-height:.9;color:#fff}
        .kt-word.last{color:var(--accent)}
        @keyframes kt-slam{from{opacity:0;transform:scale(1.9);filter:blur(12px)}to{opacity:1;transform:none;filter:blur(0)}}
        @keyframes kt-off{to{opacity:0;visibility:hidden}}`;
    } else if (p.style === "stack") {
      const size = Math.round(Math.min(200 * W, (c.portrait ? 900 : 1300) / Math.max(4, Math.max(...ws.map((w) => w.length)))));
      body = `<div class="kt-stack">${ws.map((w, i) => `<div class="kt-line${i === ws.length - 1 ? " last" : ""}"><span style="animation-delay:${f2(0.1 + i * 0.13)}s">${esc(w)}</span></div>`).join("")}</div>`;
      css = `.kt-stack{position:absolute;inset:0;display:flex;flex-direction:column;justify-content:center;padding:0 9%;font-family:var(--display);font-size:${size}px;font-weight:900;text-transform:uppercase;letter-spacing:-.035em;line-height:.92}
        .kt-line{overflow:hidden}.kt-line span{display:inline-block;animation:kt-rise .7s cubic-bezier(.16,1,.3,1) both}
        .kt-line.last{color:var(--accent)}
        @keyframes kt-rise{from{transform:translateY(105%)}to{transform:none}}`;
    } else if (p.style === "mask") {
      const fill = url && !isVideoUrl(url) ? `url("${esc(url)}") center/cover` : "linear-gradient(120deg,#fff,var(--accent))";
      const size = Math.round(Math.min(420 * W, (2100 * W * (p.text.length > 14 ? 1.8 : 1)) / Math.max(4, p.text.length)));
      body = `<div class="kt-mask" style="font-size:${size}px">${esc(p.text)}</div>`;
      css = `.kt-mask{position:absolute;inset:0;display:grid;place-items:center;text-align:center;padding:0 5%;font-family:var(--display);font-weight:900;text-transform:uppercase;letter-spacing:-.045em;line-height:.88;text-wrap:balance;background:${fill};-webkit-background-clip:text;background-clip:text;color:transparent;animation:kt-mask-${c.sceneId} ${f2(D)}s cubic-bezier(.3,0,.2,1) both}
        @keyframes kt-mask-${c.sceneId}{0%{transform:scale(1.25);background-size:160%;clip-path:inset(0 100% 0 0)}22%{clip-path:inset(0 0 0 0)}100%{transform:scale(1);background-size:115%;clip-path:inset(0 0 0 0)}}`;
    } else if (p.style === "outline" || p.style === "marquee") {
      const rows = p.style === "outline" ? 3 : 5;
      const size = p.style === "outline" ? Math.round(240 * W) : Math.round(130 * W);
      const phrase = `${p.text} — `.repeat(6);
      body = `<div class="kt-rows">${Array.from({ length: rows }, (_, r) => {
        const mid = r === Math.floor(rows / 2);
        return `<div class="kt-row${mid ? " mid" : ""}" style="animation:kt-row-${r % 2 ? "r" : "l"}-${c.sceneId} ${f2(D)}s linear both">${esc(phrase)}</div>`;
      }).join("")}</div>`;
      css = `.kt-rows{position:absolute;inset:0;display:flex;flex-direction:column;justify-content:center;gap:${p.style === "outline" ? 10 : 6}px;transform:rotate(${p.style === "marquee" ? -6 : 0}deg) scale(1.15)}
        .kt-row{white-space:nowrap;font-family:var(--display);font-size:${size}px;font-weight:900;text-transform:uppercase;letter-spacing:-.02em;line-height:1;color:transparent;-webkit-text-stroke:2px color-mix(in srgb,var(--text) 55%,transparent)}
        .kt-row.mid{color:var(--text);-webkit-text-stroke:0}
        @keyframes kt-row-l-${c.sceneId}{from{transform:translateX(0)}to{transform:translateX(-${p.style === "outline" ? 18 : 30}%)}}
        @keyframes kt-row-r-${c.sceneId}{from{transform:translateX(-${p.style === "outline" ? 18 : 30}%)}to{transform:translateX(0)}}`;
    } else {
      // glitch: RGB-split copies jittering in steps over a steady white layer
      const size = Math.round(Math.min(300 * W, (1900 * W * (p.text.length > 14 ? 1.8 : 1)) / Math.max(4, p.text.length)));
      body = `<div class="kt-gl" style="font-size:${size}px"><span class="r">${esc(p.text)}</span><span class="c">${esc(p.text)}</span><span class="w">${esc(p.text)}</span></div>`;
      css = `.kt-gl{position:absolute;inset:0;display:grid;place-items:center;text-align:center;font-family:var(--display);font-weight:900;text-transform:uppercase;letter-spacing:-.03em;line-height:.9;padding:0 6%}
        .kt-gl span{grid-area:1/1;text-wrap:balance}
        .kt-gl .r{color:#ff2a55;mix-blend-mode:screen;animation:kt-jit-a ${f2(D)}s steps(1) both}
        .kt-gl .c{color:#00e5ff;mix-blend-mode:screen;animation:kt-jit-b ${f2(D)}s steps(1) both}
        .kt-gl .w{color:#fff;animation:kt-in .25s steps(3) both}
        @keyframes kt-in{from{opacity:0;clip-path:inset(40% 0 35% 0)}to{opacity:1;clip-path:inset(0)}}
        @keyframes kt-jit-a{0%{transform:translate(-14px,4px)}10%{transform:translate(9px,-3px)}22%{transform:translate(-5px,0)}35%{transform:translate(4px,2px)}50%{transform:translate(-3px,-1px)}70%{transform:translate(6px,1px)}85%{transform:translate(-8px,3px)}100%{transform:translate(-2px,0)}}
        @keyframes kt-jit-b{0%{transform:translate(12px,-3px)}12%{transform:translate(-7px,2px)}25%{transform:translate(5px,-1px)}40%{transform:translate(-4px,1px)}55%{transform:translate(3px,0)}72%{transform:translate(-6px,-2px)}88%{transform:translate(8px,2px)}100%{transform:translate(2px,0)}}`;
    }
    return {
      html: `<div class="kt">${back}${body}</div>`,
      css: `.kt{${bleed(c)}}
        .kt-back{position:absolute;inset:-6%}
        .kt-back-m{width:100%;height:100%;object-fit:cover;display:block;filter:blur(22px) brightness(.36) saturate(1.25);animation:kt-back ${f2(D)}s linear both}
        .kt-back.hero .kt-back-m{filter:blur(3px) brightness(.42) saturate(1.1)}
        @keyframes kt-back{from{transform:scale(1.08)}to{transform:scale(1.2)}}
        ${css}`,
    };
  },
  example: {
    message: "A punchy line between shots",
    props: { text: "Zero to everything", style: "slam", asset: "none" },
    narration: "",
  },
});

// ---------------------------------------------------------------- collage
const collageBlock = shot({
  id: "collage",
  name: "Collage",
  description: "2-4 photos or clips at once (split screen, triptych, mosaic or layered cards) with staggered reveals and independent camera moves.",
  purposes: ["reveal", "feature", "demo", "proof"],
  schema: z.object({
    assets: z.array(z.string()).min(2).max(4).describe("2-4 image or video asset ids"),
    layout: z.enum(["split", "triptych", "mosaic", "layers"]).describe("arrangement"),
    text: z.string().max(40).describe("short line over the collage, may be empty"),
  }),
  minDuration: () => 1.2,
  render: (p, c): Rendered => {
    const D = c.duration + 0.3;
    const ids: string[] = p.layout === "triptych" ? p.assets.slice(0, 3) : p.layout === "split" ? p.assets.slice(0, 2) : p.assets;
    const moves = ["kc-a", "kc-b", "kc-c", "kc-d"];
    let tiles = "";
    let grid = "";
    if (p.layout === "layers") {
      // Cards at three depths, each drifting at its own speed: parallax.
      const spots = c.portrait
        ? [["8%", "6%", "84%", "40%"], ["14%", "38%", "72%", "30%"], ["4%", "64%", "60%", "28%"], ["40%", "70%", "54%", "24%"]]
        : [["4%", "10%", "46%", "62%"], ["40%", "4%", "38%", "50%"], ["56%", "44%", "40%", "50%"], ["22%", "56%", "30%", "38%"]];
      tiles = ids
        .map((id, i) => {
          const [l, t, w, h] = spots[i % spots.length];
          return `<div class="kc-card" style="left:${l};top:${t};width:${w};height:${h};z-index:${i + 1};animation:kc-pop .7s cubic-bezier(.16,1,.3,1) ${f2(0.08 + i * 0.14)}s both,kc-par-${i}-${c.sceneId} ${f2(D)}s linear both"><div class="kc-in ${moves[i]}">${media(c, id, "kc-m", String(i))}</div></div>`;
        })
        .join("");
      grid = ids.map((_, i) => `@keyframes kc-par-${i}-${c.sceneId}{from{translate:0 ${(i + 1) * 2.2}%}to{translate:0 -${(i + 1) * 2.2}%}}`).join("");
    } else {
      const cols = p.layout === "mosaic" ? 2 : ids.length;
      const rows = p.layout === "mosaic" ? Math.ceil(ids.length / 2) : 1;
      tiles = ids
        .map((id, i) => `<div class="kc-tile" style="animation:kc-reveal .75s cubic-bezier(.7,0,.2,1) ${f2(0.05 + i * 0.12)}s both"><div class="kc-in ${moves[i]}">${media(c, id, "kc-m", String(i))}</div></div>`)
        .join("");
      grid = `.kc-grid{position:absolute;inset:0;display:grid;grid-template-columns:repeat(${c.portrait && p.layout !== "mosaic" ? 1 : cols},1fr);grid-template-rows:repeat(${c.portrait && p.layout !== "mosaic" ? ids.length : rows},1fr);gap:10px;background:#000}`;
    }
    const text = p.text?.trim();
    return {
      html: `<div class="kc">${p.layout === "layers" ? `<div class="kc-bgl"></div>${tiles}` : `<div class="kc-grid">${tiles}</div>`}
        ${text ? `<div class="kc-text"><span>${esc(text)}</span></div>` : ""}</div>`,
      css: `.kc{${bleed(c)}}
        ${grid}
        .kc-bgl{position:absolute;inset:0;background:radial-gradient(90% 80% at 50% 40%,color-mix(in srgb,var(--primary) 22%,#05070a),#020304)}
        .kc-tile{position:relative;overflow:hidden}
        .kc-card{position:absolute;overflow:hidden;border-radius:22px;box-shadow:0 50px 120px -30px rgba(0,0,0,.9);border:1px solid rgba(255,255,255,.12)}
        .kc-in{position:absolute;inset:0}
        .kc-m{width:100%;height:100%;object-fit:cover;display:block}
        .kc-a{animation:kc-mv-a ${f2(D)}s cubic-bezier(.45,0,.2,1) both}.kc-b{animation:kc-mv-b ${f2(D)}s cubic-bezier(.45,0,.2,1) both}
        .kc-c{animation:kc-mv-c ${f2(D)}s cubic-bezier(.45,0,.2,1) both}.kc-d{animation:kc-mv-d ${f2(D)}s cubic-bezier(.45,0,.2,1) both}
        @keyframes kc-mv-a{from{transform:scale(1.25) translateY(5%)}to{transform:scale(1.25) translateY(-5%)}}
        @keyframes kc-mv-b{from{transform:scale(1.05)}to{transform:scale(1.3)}}
        @keyframes kc-mv-c{from{transform:scale(1.25) translateY(-5%)}to{transform:scale(1.25) translateY(5%)}}
        @keyframes kc-mv-d{from{transform:scale(1.3)}to{transform:scale(1.05)}}
        @keyframes kc-reveal{from{clip-path:inset(0 0 100% 0)}to{clip-path:inset(0)}}
        @keyframes kc-pop{from{opacity:0;transform:scale(.82) translateY(8%)}to{opacity:1;transform:none}}
        .kc-text{position:absolute;left:0;right:0;top:50%;translate:0 -50%;display:grid;place-items:center;pointer-events:none}
        .kc-text span{background:#000;color:#fff;padding:.12em .4em;font-family:var(--display);font-size:${c.portrait ? 72 : 96}px;font-weight:900;text-transform:uppercase;letter-spacing:-.03em;animation:kc-band .55s cubic-bezier(.16,1,.3,1) .45s both}
        @keyframes kc-band{from{clip-path:inset(0 100% 0 0)}to{clip-path:inset(0)}}`,
    };
  },
  example: {
    message: "Show several angles at once",
    props: { assets: ["asset_a", "asset_b", "asset_c"], layout: "triptych", text: "Every angle" },
    narration: "",
  },
});

// ---------------------------------------------------------------- Manim animation
/** A rendered Manim clip (title, counter, equation, chart, graph) played full frame, as made: no camera move. */
const animationBlock = shot({
  id: "animation",
  name: "Animation",
  description: "A Manim animation clip (animated title, counting number, LaTeX equation, bar chart or function graph), rendered in the theme colors. Made with the animate tool.",
  purposes: ["hook", "problem", "reveal", "feature", "demo", "proof", "cta"],
  schema: z.object({
    asset: z.string().describe("the animation's video asset id"),
  }),
  minDuration: () => 0.5,
  render: (p, c): Rendered => ({
    html: `<div class="an">${media(c, p.asset, "an-media", "a", 0, 1)}</div>`,
    css: `.an{${bleed(c)};background:var(--bg)}
      .an-media{position:absolute;inset:${Math.round(c.height * 0.06)}px ${Math.round(c.width * 0.05)}px;width:${c.width}px;height:${c.height}px;object-fit:cover;display:block}`,
  }),
  example: { message: "The key number, counting up", props: { asset: "asset_example" }, narration: "" },
});

export const SHOT_BLOCKS: BlockDef[] = [shotBlock, typeBlock, collageBlock, animationBlock];
