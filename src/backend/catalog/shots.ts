import { z } from "zod";
import type { BlockDef, RenderCtx, Rendered } from "./blocks.js";
import { ICON_NAMES, iconSvg } from "./icons.js";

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
const bleed = (c: RenderCtx) => `position:absolute;inset:-${c.pad.y}px -${c.pad.x}px;overflow:hidden`;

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

// ---------------------------------------------------------------- framed media
/** Entrances for framed pictures (from-state; each ends on the device at rest). */
const ENTRANCES = [
  "translate:0 14%;scale:.84",
  "translate:-26% 0;scale:.92;rotate:0 1 0 18deg",
  "translate:26% 0;scale:.92;rotate:0 1 0 -18deg",
  "translate:0 -10%;scale:.9;rotate:1 0 0 -22deg",
  "translate:0 0;scale:1.22",
];
export const FRAMES = ["full", "browser", "laptop", "phone", "card", "split", "mask"] as const;

/**
 * A picture shown inside a designed frame over the scene's own background (not full-bleed): a browser window or
 * laptop for screenshots (their text stays readable, uncropped), a phone, a tilted floating card, two cards
 * side by side, or a circular mask that opens onto the full picture. Devices swing in in 3D and keep drifting;
 * the picture inside keeps its own slow camera move. Words sit beside the frame in the design's display type.
 */
function framedShot(p: any, c: RenderCtx, cam: { kf: string; ease: string }): Rendered {
  const sid = c.sceneId;
  const D = c.duration + 0.3;
  const frame = p.frame as (typeof FRAMES)[number];
  // How the frame arrives, different from cut to cut (picked from the shot's own id): one entrance for every device
  // shot made a film of identical moves.
  const entrance = [...sid].reduce((a, ch) => a + ch.charCodeAt(0), 0) % ENTRANCES.length;
  const text = (p.textStyle === "none" ? "" : p.text || "").trim();
  const img = (id: string, key: string) => media(c, id, "shf-media", key, p.start ?? 0, ({ slow: 0.5, normal: 1, fast: 1.6 } as Record<string, number>)[p.speed as string] ?? 1);
  const pos = ({ center: "50% 50%", left: "20% 50%", right: "80% 50%", top: "50% 20%", bottom: "50% 80%" } as Record<string, string>)[p.focus as string] ?? "50% 50%";
  if (frame === "mask") {
    return {
      html: `<div class="shm" style="${bleed(c)}"><div class="shm-open"><div class="shm-cam">${img(p.asset, "a")}</div></div>
        ${text ? `<div class="shm-txt">${esc(text)}</div>` : ""}</div>`,
      css: `.shm{background:var(--bg)}
        .shm-open{position:absolute;inset:0;animation:shm-open-${sid} 1.1s cubic-bezier(.7,0,.2,1) .05s both}
        @keyframes shm-open-${sid}{from{clip-path:circle(0% at 50% 50%)}to{clip-path:circle(75% at 50% 50%)}}
        .shm-cam{position:absolute;inset:0;animation:shc-${sid} ${f2(D)}s ${cam.ease} both}
        @keyframes shc-${sid}{${cam.kf}}
        .shf-media{width:100%;height:100%;object-fit:cover;object-position:${pos};display:block}
        .shm-txt{position:absolute;left:7%;bottom:12%;max-width:70%;font-family:var(--display);font-weight:800;font-size:${c.portrait ? 80 : 108}px;line-height:1;color:#fff;letter-spacing:calc(-.03em * var(--track,1));text-shadow:0 6px 50px rgba(0,0,0,.6);animation:lr-rise .8s var(--ease) .7s both}`,
    };
  }
  const side = !!text && !c.portrait;
  // Device width (fraction of the frame) and the picture's shape inside it.
  const devW = frame === "phone" ? (c.portrait ? 0.58 : 0.22) : frame === "split" ? (side ? 0.28 : 0.37) : side ? 0.5 : 0.6;
  const screenAR = frame === "phone" ? "9/19.5" : frame === "card" || frame === "split" ? "4/3" : "16/10";
  const chrome = frame === "browser" ? `<div class="shf-bar"><i></i><i></i><i></i><b></b></div>` : "";
  const device = (id: string, key: string, tilt: number, delay: number) =>
    `<div class="shf-swing" style="--tilt:${tilt}deg;animation-delay:${f2(delay)}s,0s"><div class="shf-dev shf-${frame}" style="width:${Math.round(devW * c.width)}px">
      ${chrome}<div class="shf-screen" style="aspect-ratio:${screenAR}"><div class="shf-cam">${img(id, key)}</div></div>
      ${frame === "laptop" ? `<div class="shf-base"></div>` : ""}
    </div></div>`;
  const devices = frame === "split" ? device(p.asset, "a", 10, 0.05) + device(p.asset2 || p.asset, "b", -10, 0.25) : device(p.asset, "a", side ? -14 : -8, 0.05);
  const screenshot = frame === "browser" || frame === "laptop";
  return {
    html: `<div class="shf ${side ? "shf-side" : ""}">
      ${side ? `<div class="shf-words">${wordsOf(text).map((w, i) => `<span class="lr-in" style="--d:${f2(0.35 + i * 0.08)}s">${esc(w)}</span>`).join(" ")}</div>` : ""}
      <div class="shf-stage">${devices}</div>
    </div>`,
    css: `.shf{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;gap:4%}
      .shf-side{justify-content:space-between;padding:0 2%}
      .shf-words{flex:0 0 34%;font-family:var(--display);font-weight:800;font-size:${c.portrait ? 76 : 96}px;line-height:1.02;letter-spacing:calc(-.035em * var(--track,1));color:var(--text);text-wrap:balance}
      .shf-words span{display:inline-block}
      .shf-stage{position:relative;display:flex;gap:4%;align-items:center;justify-content:center;perspective:1800px;flex:1 1 auto}
      .shf-stage::before{content:"";position:absolute;left:50%;top:50%;width:90%;height:120%;translate:-50% -50%;border-radius:50%;background:radial-gradient(closest-side,color-mix(in srgb,var(--primary) 30%,transparent),transparent);filter:blur(30px);pointer-events:none}
      .shf-swing{transform-style:preserve-3d;animation:shf-in-${sid} .95s cubic-bezier(.16,1,.3,1) both,shf-drift-${sid} ${f2(D)}s ease-in-out both}
      @keyframes shf-in-${sid}{from{opacity:0;${ENTRANCES[entrance]}}to{opacity:1;translate:0 0;scale:1;rotate:none}}
      @keyframes shf-drift-${sid}{from{transform:rotateY(var(--tilt)) rotateX(7deg)}to{transform:rotateY(calc(var(--tilt) * -.35)) rotateX(2deg)}}
      .shf-dev{position:relative;border-radius:22px;background:var(--surface);border:1.5px solid rgba(var(--ink),.32);box-shadow:0 0 0 1px rgba(0,0,0,.2),0 0 60px -10px color-mix(in srgb,var(--primary) 45%,transparent),0 60px 120px -40px rgba(0,0,0,.7);overflow:hidden}
      .shf-phone{border-radius:56px;padding:14px;background:#0c0d10;border:2px solid rgba(255,255,255,.12)}
      .shf-phone .shf-screen{border-radius:44px}
      .shf-laptop{border-radius:18px 18px 6px 6px;padding:16px 16px 0;background:#121317;overflow:visible}
      .shf-laptop .shf-screen{border-radius:6px}
      .shf-base{position:absolute;left:-7%;right:-7%;bottom:-26px;height:26px;background:linear-gradient(#2a2c31,#16171a);border-radius:0 0 18px 18px}
      .shf-card,.shf-split{border-radius:30px}
      .shf-bar{height:46px;display:flex;align-items:center;gap:10px;padding:0 18px;background:color-mix(in srgb,var(--surface) 92%,var(--text));border-bottom:1px solid rgba(var(--ink),.1)}
      .shf-bar i{width:13px;height:13px;border-radius:50%;background:rgba(var(--ink),.22)}
      .shf-bar b{flex:0 0 38%;height:22px;margin-left:16%;border-radius:11px;background:rgba(var(--ink),.08)}
      .shf-screen{position:relative;overflow:hidden;width:100%}
      .shf-cam{position:absolute;inset:0;animation:shc-${sid} ${f2(D)}s ${cam.ease} both}
      @keyframes shc-${sid}{${screenshot ? "from{transform:scale(1.0)}to{transform:scale(1.08)}" : cam.kf}}
      .shf-media{width:100%;height:100%;object-fit:cover;object-position:${screenshot ? "50% 0%" : pos};display:block}`,
  };
}

// ---------------------------------------------------------------- shot
export const TEXT_STYLES = ["none", "slam", "lower", "corner", "outline", "split"] as const;

const shotBlock = shot({
  id: "shot",
  name: "Cinematic shot",
  media: ["image", "video"],
  film: true,
  schema: z.object({
    asset: z.string(),
    camera: z.enum(CAMERAS),
    text: z.string().max(48),
    textStyle: z.enum(TEXT_STYLES),
    focus: z.enum(["center", "left", "right", "top", "bottom"]),
    start: z.number().min(0).max(600).default(0),
    speed: z.enum(["slow", "normal", "fast"]).default("normal"),
    frame: z.enum(FRAMES).default("full"),
    asset2: z.string().default(""),
  }),
  minDuration: () => 0.5,
  render: (p, c): Rendered => {
    const seed = [...c.sceneId].reduce((a, ch) => a + ch.charCodeAt(0), 0) % 97;
    const kfName = `shc-${c.sceneId}`;
    const cam = cameraKf(p.camera, seed);
    if (p.frame && p.frame !== "full") return framedShot(p, c, cam);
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
        .sh-slam{position:absolute;inset:0;display:grid;place-items:center;text-align:center;padding:0 6%;font-family:var(--display);font-weight:900;line-height:.92;letter-spacing:calc(-.035em * var(--track,1));text-transform:uppercase;text-wrap:balance;color:#fff;text-shadow:0 8px 60px rgba(0,0,0,.45);animation:sh-slam .55s cubic-bezier(.2,1.35,.35,1) .1s both}
        @keyframes sh-slam{from{opacity:0;transform:scale(2.3);filter:blur(16px)}to{opacity:1;transform:none;filter:blur(0)}}
        .sh-lower{position:absolute;left:7%;right:28%;bottom:13%;font-family:var(--display);font-size:${c.portrait ? 78 : 104}px;font-weight:800;line-height:1;letter-spacing:calc(-.03em * var(--track,1));color:#fff;text-wrap:balance}
        .sh-lower span{display:inline-block;animation:sh-up .6s cubic-bezier(.16,1,.3,1) both}
        @keyframes sh-up{from{opacity:0;transform:translateY(60%);filter:blur(8px)}to{opacity:1;transform:none;filter:blur(0)}}
        .sh-corner{position:absolute;left:6%;top:9%;display:flex;align-items:center;gap:22px;font-size:${c.portrait ? 30 : 34}px;font-weight:700;letter-spacing:.32em;text-transform:uppercase;color:#fff}
        .sh-corner i{display:block;height:2px;width:90px;background:var(--accent);transform-origin:left;animation:sh-line .6s cubic-bezier(.16,1,.3,1) .1s both}
        .sh-corner span{animation:sh-fade .5s ease .3s both}
        @keyframes sh-line{from{transform:scaleX(0)}to{transform:scaleX(1)}}
        @keyframes sh-fade{from{opacity:0;letter-spacing:.5em}to{opacity:1}}
        .sh-outline{position:absolute;left:0;right:0;top:50%;translate:0 -50%;white-space:nowrap;text-align:center;font-family:var(--display);font-weight:900;text-transform:uppercase;letter-spacing:calc(-.02em * var(--track,1));line-height:1;color:transparent;-webkit-text-stroke:3px rgba(255,255,255,.9);animation:sh-drift-${c.sceneId} ${f2(D)}s linear both}
        @keyframes sh-drift-${c.sceneId}{from{transform:translateX(8%)}to{transform:translateX(-8%)}}
        .sh-split{position:absolute;font-family:var(--display);font-size:${c.portrait ? 96 : 128}px;font-weight:900;text-transform:uppercase;letter-spacing:calc(-.03em * var(--track,1));line-height:.95;color:#fff}
        .sh-split.a{left:6%;top:10%;animation:sh-from-left .7s cubic-bezier(.16,1,.3,1) .05s both}
        .sh-split.b{right:6%;bottom:10%;text-align:right;color:var(--accent);animation:sh-from-right .7s cubic-bezier(.16,1,.3,1) .18s both}
        @keyframes sh-from-left{from{opacity:0;transform:translateX(-30%)}to{opacity:1;transform:none}}
        @keyframes sh-from-right{from{opacity:0;transform:translateX(30%)}to{opacity:1;transform:none}}`,
    };
  },
});

// ---------------------------------------------------------------- kinetic typography
export const TYPE_STYLES = ["slam", "stack", "mask", "outline", "marquee", "glitch", "title"] as const;

const typeBlock = shot({
  id: "type",
  name: "Kinetic type",
  film: true,
  schema: z.object({
    text: z.string().min(1).max(60),
    style: z.enum(TYPE_STYLES),
    asset: z.string(),
  }),
  minDuration: (p) => (p.style === "slam" ? 0.35 * wordsOf(p.text).length + 0.5 : 1),
  render: (p, c): Rendered => {
    const ws = wordsOf(p.text);
    const D = c.duration;
    const url = p.asset && p.asset !== "none" ? c.assetUrl(p.asset) : null;
    const W = c.portrait ? 1 : 1.35;
    const back = url && p.style !== "mask" ? `<div class="kt-back${p.style === "title" ? " hero" : ""}">${media(c, p.asset, "kt-back-m", "bk")}</div>` : "";
    // White words over the darkened photo backdrop; on a bare theme background, the theme's own text color (white on
    // a light theme read as blank cards: "Crumb & Co" in white on a near-white page).
    const ink = back ? "#fff" : "var(--text)";
    const shade = (a: number, r: number) => (back || c.theme.mode !== "light" ? `text-shadow:0 ${Math.round(r / 8)}px ${r}px rgba(0,0,0,${a})` : "text-shadow:none");
    let body = "";
    let css = "";
    if (p.style === "title") {
      // End card: the name, big and centred, white, tracking in over the darkened hero shot; a thin rule in the
      // theme color draws under it.
      const longest = Math.max(5, ...ws.map((w) => w.length));
      const size = Math.round(Math.min(c.portrait ? 190 : 250, (c.portrait ? 1400 : 2300) / longest));
      body = `<div class="kt-title"><div class="kt-title-t" style="font-size:${size}px">${esc(p.text)}</div><i class="kt-title-rule"></i></div>`;
      css = `.kt-title{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:${Math.round(size * 0.22)}px;padding:0 6%;text-align:center}
        .kt-title-t{font-family:var(--display);font-weight:900;text-transform:uppercase;line-height:.9;color:${ink};text-wrap:balance;${shade(0.55, 80)};animation:kt-title-in 1.2s cubic-bezier(.16,1,.3,1) .12s both}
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
      css = `.kt-word{position:absolute;inset:0;display:grid;place-items:center;font-family:var(--display);font-weight:900;text-transform:uppercase;letter-spacing:calc(-.04em * var(--track,1));line-height:.9;color:${ink}}
        .kt-word.last{color:${back ? "var(--accent)" : "var(--accent-ink)"}}
        @keyframes kt-slam{from{opacity:0;transform:scale(1.9);filter:blur(12px)}to{opacity:1;transform:none;filter:blur(0)}}
        @keyframes kt-off{to{opacity:0;visibility:hidden}}`;
    } else if (p.style === "stack") {
      const size = Math.round(Math.min(200 * W, (c.portrait ? 900 : 1300) / Math.max(4, Math.max(...ws.map((w) => w.length)))));
      body = `<div class="kt-stack" data-fit-group>${ws.map((w, i) => `<div class="kt-line${i === ws.length - 1 ? " last" : ""}"><span style="animation-delay:${f2(0.1 + i * 0.13)}s">${esc(w)}</span></div>`).join("")}</div>`;
      css = `.kt-stack{position:absolute;inset:0;display:flex;flex-direction:column;justify-content:center;padding:0 9%;font-family:var(--display);font-size:${size}px;font-weight:900;text-transform:uppercase;letter-spacing:calc(-.035em * var(--track,1));line-height:.92}
        .kt-line{overflow:hidden}.kt-line span{display:inline-block;animation:kt-rise .7s cubic-bezier(.16,1,.3,1) both}
        .kt-line.last{color:${back ? "var(--accent)" : "var(--accent-ink)"}}
        @keyframes kt-rise{from{transform:translateY(105%)}to{transform:none}}`;
    } else if (p.style === "mask") {
      const fill = url && !isVideoUrl(url) ? `url("${esc(url)}") center/cover` : "linear-gradient(120deg,var(--text),var(--accent-ink))";
      const size = Math.round(Math.min(420 * W, (2100 * W * (p.text.length > 14 ? 1.8 : 1)) / Math.max(4, p.text.length)));
      body = `<div class="kt-mask" style="font-size:${size}px">${esc(p.text)}</div>`;
      css = `.kt-mask{position:absolute;inset:0;display:grid;place-items:center;text-align:center;padding:0 16%;font-family:var(--display);font-weight:900;text-transform:uppercase;letter-spacing:calc(-.045em * var(--track,1));line-height:.88;text-wrap:balance;background:${fill};-webkit-background-clip:text;background-clip:text;color:transparent;animation:kt-mask-${c.sceneId} ${f2(D)}s cubic-bezier(.3,0,.2,1) both}
        @keyframes kt-mask-${c.sceneId}{0%{transform:scale(1.25);background-size:160%;clip-path:inset(0 100% 0 0)}22%{clip-path:inset(0 0 0 0)}100%{transform:scale(1);background-size:115%;clip-path:inset(0 0 0 0)}}`;
    } else if (p.style === "outline" || p.style === "marquee") {
      const rows = p.style === "outline" ? 3 : 5;
      const size = p.style === "outline" ? Math.round(240 * W) : Math.round(130 * W);
      const phrase = `${p.text} — `.repeat(6);
      body = `<div class="kt-rows" data-nofit>${Array.from({ length: rows }, (_, r) => {
        const mid = r === Math.floor(rows / 2);
        return `<div class="kt-row${mid ? " mid" : ""}" data-nofit style="animation:kt-row-${r % 2 ? "r" : "l"}-${c.sceneId} ${f2(D)}s linear both">${esc(phrase)}</div>`;
      }).join("")}</div>`;
      css = `.kt-rows{position:absolute;inset:0;display:flex;flex-direction:column;justify-content:center;gap:${p.style === "outline" ? 10 : 6}px;transform:rotate(${p.style === "marquee" ? -6 : 0}deg) scale(1.15)}
        .kt-row{white-space:nowrap;font-family:var(--display);font-size:${size}px;font-weight:900;text-transform:uppercase;letter-spacing:calc(-.02em * var(--track,1));line-height:1;color:transparent;-webkit-text-stroke:2px color-mix(in srgb,var(--text) 55%,transparent)}
        .kt-row.mid{color:var(--text);-webkit-text-stroke:0}
        @keyframes kt-row-l-${c.sceneId}{from{transform:translateX(0)}to{transform:translateX(-${p.style === "outline" ? 18 : 30}%)}}
        @keyframes kt-row-r-${c.sceneId}{from{transform:translateX(-${p.style === "outline" ? 18 : 30}%)}to{transform:translateX(0)}}`;
    } else {
      // glitch: RGB-split copies jittering in steps over a steady layer (screen-blended on dark, multiplied on light)
      const blend = back || c.theme.mode !== "light" ? "screen" : "multiply";
      const size = Math.round(Math.min(300 * W, (1900 * W * (p.text.length > 14 ? 1.8 : 1)) / Math.max(4, p.text.length)));
      body = `<div class="kt-gl" style="font-size:${size}px"><span class="r">${esc(p.text)}</span><span class="c">${esc(p.text)}</span><span class="w">${esc(p.text)}</span></div>`;
      css = `.kt-gl{position:absolute;inset:0;display:grid;place-items:center;text-align:center;font-family:var(--display);font-weight:900;text-transform:uppercase;letter-spacing:calc(-.03em * var(--track,1));line-height:.9;padding:0 6%}
        .kt-gl span{grid-area:1/1;text-wrap:balance}
        .kt-gl .r{color:#ff2a55;mix-blend-mode:${blend};animation:kt-jit-a ${f2(D)}s steps(1) both}
        .kt-gl .c{color:#00e5ff;mix-blend-mode:${blend};animation:kt-jit-b ${f2(D)}s steps(1) both}
        .kt-gl .w{color:${ink};animation:kt-in .25s steps(3) both}
        @keyframes kt-in{from{opacity:0;clip-path:inset(40% 0 35% 0)}to{opacity:1;clip-path:inset(0)}}
        @keyframes kt-jit-a{0%{transform:translate(-14px,4px)}10%{transform:translate(9px,-3px)}22%{transform:translate(-5px,0)}35%{transform:translate(4px,2px)}50%{transform:translate(-3px,-1px)}70%{transform:translate(6px,1px)}85%{transform:translate(-8px,3px)}100%{transform:translate(-2px,0)}}
        @keyframes kt-jit-b{0%{transform:translate(12px,-3px)}12%{transform:translate(-7px,2px)}25%{transform:translate(5px,-1px)}40%{transform:translate(-4px,1px)}55%{transform:translate(3px,0)}72%{transform:translate(-6px,-2px)}88%{transform:translate(8px,2px)}100%{transform:translate(2px,0)}}`;
    }
    return {
      html: `<div class="kt">${back}${body}</div>`,
      css: `.kt{${bleed(c)}}
        .kt-back{position:absolute;inset:-6%}
        .kt-back-m{width:100%;height:100%;object-fit:cover;display:block;filter:blur(22px) brightness(.36) saturate(1.25);animation:kt-back ${f2(D)}s linear both}
        .kt-back.hero .kt-back-m{filter:blur(12px) brightness(.3) saturate(1.1)}
        @keyframes kt-back{from{transform:scale(1.08)}to{transform:scale(1.2)}}
        ${css}`,
    };
  },
});

// ---------------------------------------------------------------- collage
export const COLLAGE_LAYOUTS = ["split", "triptych", "mosaic", "layers"] as const;

const collageBlock = shot({
  id: "collage",
  name: "Collage",
  media: ["image", "video"],
  film: true,
  schema: z.object({
    assets: z.array(z.string()).min(2).max(4),
    layout: z.enum(COLLAGE_LAYOUTS),
    text: z.string().max(40),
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
        .kc-text span{max-width:84%;text-align:center;text-wrap:balance;background:#000;color:#fff;padding:.12em .4em;font-family:var(--display);font-size:${c.portrait ? 72 : 96}px;font-weight:900;text-transform:uppercase;letter-spacing:calc(-.03em * var(--track,1));animation:kc-band .55s cubic-bezier(.16,1,.3,1) .45s both}
        @keyframes kc-band{from{clip-path:inset(0 100% 0 0)}to{clip-path:inset(0)}}`,
    };
  },
});

// ---------------------------------------------------------------- symbol
// One big line icon drawing itself on (every shape has pathLength=1, so one dashoffset animation draws it) over a
// soft halo in the brand color, with an optional short line under it. What a film shows of its subject when the user
// has no photos (a loaf, a running shoe, a water drop), and a visual beat for storyboards.
const symbolBlock = shot({
  id: "symbol",
  name: "Symbol",
  film: true,
  schema: z.object({
    icon: z.enum(ICON_NAMES),
    text: z.string().max(60),
  }),
  minDuration: () => 1.4,
  render: (p, c): Rendered => {
    const D = c.duration;
    const text = p.text.trim();
    const size = Math.round(Math.min(c.safe.width, c.safe.height) * (!text ? 0.56 : text.length > 24 ? 0.34 : 0.42));
    const draw = Math.min(1.4, Math.max(0.6, D * 0.45));
    const longest = Math.max(6, ...wordsOf(text).map((w) => w.length));
    const tsize = Math.round(Math.min(c.portrait ? 104 : 118, (c.portrait ? 1250 : 1900) / longest));
    return {
      html: `<div class="sy"><div class="sy-ic" style="flex-basis:${size}px"><i class="sy-halo"></i>${iconSvg(p.icon, size, 1, "sy-svg")}</div>${text ? `<div class="sy-t" data-fit-group style="font-size:${tsize}px">${esc(text)}</div>` : ""}</div>`,
      css: `.sy{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:${Math.round(size * 0.14)}px;padding:0 7%;text-align:center}
        .sy-ic{position:relative;flex:0 1 auto;min-height:0;aspect-ratio:1/1;color:var(--text);animation:sy-breathe ${f2(D)}s cubic-bezier(.3,0,.3,1) both}
        .sy-halo{position:absolute;inset:-34%;border-radius:50%;background:radial-gradient(circle,color-mix(in srgb,var(--primary) 34%,transparent),transparent 64%);animation:sy-halo 1.3s cubic-bezier(.16,1,.3,1) both}
        .sy-svg{position:relative;display:block;width:100%;height:100%;overflow:visible;filter:drop-shadow(0 0 ${Math.round(size * 0.035)}px color-mix(in srgb,var(--primary) 75%,transparent))}
        .sy-svg *{stroke-dasharray:1 1;stroke-dashoffset:1;animation:sy-draw ${f2(draw)}s cubic-bezier(.65,0,.25,1) .1s forwards}
        .sy-t{flex:none;max-width:100%;font-family:var(--display);font-weight:850;text-transform:uppercase;line-height:.98;letter-spacing:calc(-.025em * var(--track,1));text-wrap:balance;color:var(--text);transform-origin:50% 0;animation:sy-in .7s var(--ease) ${f2(draw * 0.7)}s both}
        @keyframes sy-draw{to{stroke-dashoffset:0}}
        @keyframes sy-in{from{opacity:0;transform:scale(.92);filter:blur(8px)}to{opacity:1;transform:none;filter:blur(0)}}
        @keyframes sy-halo{from{opacity:0;transform:scale(.4)}to{opacity:1;transform:none}}
        @keyframes sy-breathe{from{transform:scale(.94)}to{transform:scale(1.04)}}`,
    };
  },
});

export const SHOT_BLOCKS: BlockDef[] = [shotBlock, typeBlock, collageBlock, symbolBlock];
