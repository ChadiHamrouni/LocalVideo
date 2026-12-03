import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import puppeteer, { type Browser, type Page } from "puppeteer-core";
import sharp from "sharp";
import { HF_RUNTIME_FILE } from "../paths.js";
import { contrast } from "./contrast.js";
import { browserPath, exclusive } from "./hyperframes.js";

/**
 * Text layout check, from the page itself rather than pictures of it: each scene's standalone page (the one renders
 * use) is loaded in Chrome with the HyperFrames runtime, stepped through its timeline, and at every step the box
 * of every visible piece of text is read, with all motion applied (entrances, the stage camera's push-ins, 3D
 * moves). Text whose ink leaves the frame or is cut by a clipping box around it, for long enough to be seen, is a
 * finding. Exact, every moment of the scene (not a few sampled frames), and no model: OCR stays a backstop for
 * text drawn inside images.
 */

/** Seconds between checked moments. */
const STEP = 0.1;
/** Pixels of ink past an edge before it counts (anti-aliasing, sub-pixel layout). */
const TOLERANCE = 3;
/** Text must be out for this long (and for this share of the time it's visible) to count: entrances fly in. */
const MIN_SECONDS = 0.35;
const MIN_SHARE = 0.25;
/** Moments (share of the scene) where contrast is measured: after entrances, before exits. */
const CONTRAST_AT = [0.5, 0.7, 0.88];
/** Text this tall (px at 1080 lines) is "large" (WCAG: 3:1 is enough; smaller text needs 4.5:1). */
const LARGE_TEXT_PX = 40;
// Held opacity below this marks text dimmed on purpose; film grain moves measured ratios by about this much.
const DIMMED = 0.95;
const NOISE = 0.15;

export interface LayoutFinding {
  /** off: past the picture's edge; clipped: cut by a box around it (overflow hidden); spill: out of a visible card;
   * contrast: too close in brightness to what is behind it to read. */
  kind: "off" | "clipped" | "spill" | "contrast";
  side: "left" | "right" | "top" | "bottom";
  /** Worst overrun in frame pixels. */
  px: number;
  /** contrast findings: the measured ratio and the one needed. */
  ratio?: number;
  need?: number;
  from: number;
  to: number;
  text: string;
}

/**
 * In-page measurement. Range rects give each text node's line boxes with every transform applied; canvas metrics
 * turn the line box into the ink box (a display face's line box is much taller than its capitals, and a tight
 * line-height clips the box, not the letters).
 */
const MEASURE = String.raw`(function () {
  var root = document.getElementById("root");
  var W = +root.getAttribute("data-width"), H = +root.getAttribute("data-height");
  var ctx = document.createElement("canvas").getContext("2d");
  var gid = 0, range = document.createRange();
  function ink(el, text) {
    var s = getComputedStyle(el);
    var t = s.textTransform === "uppercase" ? text.toUpperCase() : s.textTransform === "lowercase" ? text.toLowerCase() : text;
    ctx.font = s.fontStyle + " " + s.fontWeight + " " + s.fontSize + " " + s.fontFamily;
    try { ctx.letterSpacing = s.letterSpacing === "normal" ? "0px" : s.letterSpacing; } catch (e) {}
    var m = ctx.measureText(t);
    var box = (m.fontBoundingBoxAscent + m.fontBoundingBoxDescent) || parseFloat(s.fontSize);
    // Fractions of the line box (top/bottom) that hold no ink, and of the advance (left/right).
    return {
      top: Math.max(0, (m.fontBoundingBoxAscent - m.actualBoundingBoxAscent) / box),
      bottom: Math.max(0, (m.fontBoundingBoxDescent - m.actualBoundingBoxDescent) / box),
      left: m.width > 0 ? Math.max(0, -m.actualBoundingBoxLeft) / m.width : 0,
      right: m.width > 0 ? Math.max(0, m.width - m.actualBoundingBoxRight) / m.width : 0,
    };
  }
  function visible(el) {
    var op = 1;
    for (var e = el; e && e.nodeType === 1; e = e.parentElement) {
      var s = getComputedStyle(e);
      if (s.display === "none" || s.visibility === "hidden") return false;
      op *= parseFloat(s.opacity);
    }
    return op >= 0.2;
  }
  // The visible picture: the frame minus overlays that cover its edges (a cinematic look's letterbox bars).
  function edges() {
    var e = { left: 0, top: 0, right: W, bottom: H };
    Array.prototype.forEach.call(document.querySelectorAll("[data-cover]"), function (c) {
      var r = c.getBoundingClientRect();
      if (r.width < W * 0.9 || r.height < 1) return;
      if (r.top <= 1) e.top = Math.max(e.top, r.bottom);
      else if (r.bottom >= H - 1) e.bottom = Math.min(e.bottom, r.top);
    });
    return e;
  }
  window.__lrTextBoxes = function () {
    var out = [];
    var E = edges();
    var walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    var n;
    while ((n = walk.nextNode())) {
      var text = n.textContent;
      if (!/\S/.test(text)) continue;
      var el = n.parentElement;
      if (!el || el.closest("[data-nofit],script,style,noscript,title")) continue;
      if (!visible(el)) continue;
      range.selectNodeContents(n);
      var rs = Array.prototype.filter.call(range.getClientRects(), function (r) { return r.width > 0.5 && r.height > 0.5; });
      if (!rs.length) continue;
      var f = ink(el, text.trim());
      var L = 1e9, T = 1e9, R = -1e9, B = -1e9;
      rs.forEach(function (r) {
        L = Math.min(L, r.left + r.width * f.left); R = Math.max(R, r.right - r.width * f.right);
        T = Math.min(T, r.top + r.height * f.top); B = Math.max(B, r.bottom - r.height * f.bottom);
      });
      if (!el.hasAttribute("data-lr-gid")) el.setAttribute("data-lr-gid", String(++gid));
      var id = el.getAttribute("data-lr-gid") + ":" + text.trim().slice(0, 24);
      var off = [["left", E.left - L], ["right", R - E.right], ["top", E.top - T], ["bottom", B - E.bottom]].sort(function (a, b) { return b[1] - a[1]; })[0];
      var clip = ["left", 0];
      // Boxes that clip their content (overflow hidden/clip), smaller than the frame (the frame check covers those).
      for (var e = el.parentElement; e && e !== root; e = e.parentElement) {
        var s = getComputedStyle(e);
        var cx = /hidden|clip/.test(s.overflowX), cy = /hidden|clip/.test(s.overflowY);
        if (!cx && !cy) continue;
        var a = e.getBoundingClientRect();
        if (a.width >= W * 0.98 && a.height >= H * 0.98) continue;
        var c = [];
        if (cx) c.push(["left", a.left - L], ["right", R - a.right]);
        if (cy) c.push(["top", a.top - T], ["bottom", B - a.bottom]);
        c.forEach(function (x) { if (x[1] > clip[1]) clip = x; });
      }
      // Visible boxes around the text (a card, a node, a chip: a background, border or shadow), smaller than the
      // frame: text whose ink spills out of one looks broken even though nothing clips it.
      var spill = ["left", 0];
      for (var v = el; v && v !== root; v = v.parentElement) {
        var vs = getComputedStyle(v);
        var bg = vs.backgroundColor.match(/[\d.]+/g);
        // A border makes a box only when it goes all the way round (a chart's left and bottom axes are not a card).
        var framed = ["Top", "Right", "Bottom", "Left"].every(function (s) { return parseFloat(vs["border" + s + "Width"]) > 0 && vs["border" + s + "Style"] !== "none"; });
        var boxed = (bg && (bg.length < 4 || +bg[3] > 0.05) && vs.backgroundColor !== "transparent") || vs.backgroundImage !== "none" ||
          framed || vs.boxShadow !== "none";
        // A background clipped to the letters (gradient or image text) paints the text, not a box around it.
        if (!boxed || vs.display === "inline" || vs.backgroundClip === "text" || vs.webkitBackgroundClip === "text") continue;
        var vr = v.getBoundingClientRect();
        if (vr.width >= W * 0.98 && vr.height >= H * 0.98) continue;
        // A card holds its text: a label placed beside a box (a value above a chart's dot, a name under an axis) isn't
        // in it. Text spilling out of a card still has its middle or its first letter inside it.
        var cy0 = (rs[0].top + rs[0].bottom) / 2;
        var holds = function (x, y) { return x >= vr.left && x <= vr.right && y >= vr.top && y <= vr.bottom; };
        if (!holds((L + R) / 2, (T + B) / 2) && !holds(rs[0].left + 2, cy0)) continue;
        [["left", vr.left - L], ["right", R - vr.right], ["top", vr.top - T], ["bottom", B - vr.bottom]].forEach(function (x) { if (x[1] > spill[1]) spill = x; });
      }
      out.push({ id: id, text: text.trim().slice(0, 40), off: off, clip: clip, spill: spill });
    }
    return out;
  };
  // Each visible piece of text with its line-box area (inside the frame), color and opacity, for the contrast check.
  // Text painted by a clipped background (gradient or image letters) is marked and left out: its color varies.
  // Any CSS color (color-mix, oklch, color(srgb ...)) as plain rgba, read back from a 1px canvas.
  var swatch = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  var asRgba = function (c) {
    swatch.clearRect(0, 0, 1, 1); swatch.fillStyle = "#000"; swatch.fillStyle = c; swatch.fillRect(0, 0, 1, 1);
    var d = swatch.getImageData(0, 0, 1, 1).data;
    return "rgba(" + d[0] + "," + d[1] + "," + d[2] + "," + (d[3] / 255).toFixed(3) + ")";
  };
  window.__lrTextInk = function () {
    var out = [];
    var walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    var n;
    while ((n = walk.nextNode())) {
      if (!/\S/.test(n.textContent)) continue;
      var el = n.parentElement;
      if (!el || el.closest("[data-nofit],script,style,noscript,title") || !visible(el)) continue;
      var s = getComputedStyle(el);
      if (s.backgroundClip === "text" || s.webkitBackgroundClip === "text") { el.setAttribute("data-lr-cliptext", ""); continue; }
      range.selectNodeContents(n);
      var L = 1e9, T = 1e9, R = -1e9, B = -1e9;
      Array.prototype.forEach.call(range.getClientRects(), function (r) {
        if (r.width < 0.5 || r.height < 0.5) return;
        L = Math.min(L, r.left); T = Math.min(T, r.top); R = Math.max(R, r.right); B = Math.max(B, r.bottom);
      });
      L = Math.max(0, L); T = Math.max(0, T); R = Math.min(W, R); B = Math.min(H, B);
      if (R - L < 4 || B - T < 4) continue;
      var op = 1;
      for (var e = el; e && e.nodeType === 1; e = e.parentElement) op *= parseFloat(getComputedStyle(e).opacity);
      if (!el.hasAttribute("data-lr-gid")) el.setAttribute("data-lr-gid", String(++gid));
      out.push({ id: el.getAttribute("data-lr-gid") + ":" + n.textContent.trim().slice(0, 24), text: n.textContent.trim().slice(0, 40),
        x: Math.round(L), y: Math.round(T), w: Math.round(R - L), h: Math.round(B - T), color: asRgba(s.color), opacity: op, size: parseFloat(s.fontSize) });
    }
    return out;
  };
})();`;

// What is behind the text: every glyph made invisible (gradient-painted letters hidden), the rest of the frame as is.
const HIDE_TEXT = `*{color:transparent!important;-webkit-text-fill-color:transparent!important;text-shadow:none!important;-webkit-text-stroke-color:transparent!important}[data-lr-cliptext]{opacity:0!important}`;

/** Background colors under a rect of raw RGB pixels (the darkest fifth, the median, the lightest fifth by luminance). */
function under(px: Buffer, width: number, r: { x: number; y: number; w: number; h: number }): number[][] {
  const lin = (v: number) => ((v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
  const stride = Math.max(1, Math.floor(Math.sqrt((r.w * r.h) / 4000)));
  const got: number[][] = [];
  for (let y = r.y; y < r.y + r.h; y += stride)
    for (let x = r.x; x < r.x + r.w; x += stride) {
      const i = (y * width + x) * 3;
      got.push([px[i], px[i + 1], px[i + 2], 0.2126 * lin(px[i]) + 0.7152 * lin(px[i + 1]) + 0.0722 * lin(px[i + 2])]);
    }
  got.sort((a, b) => a[3] - b[3]);
  const at = (q: number) => got[Math.min(got.length - 1, Math.floor(q * got.length))].slice(0, 3);
  return got.length ? [at(0.2), at(0.5), at(0.8)] : [];
}

type Ink = { id: string; text: string; x: number; y: number; w: number; h: number; color: string; opacity: number; size: number };

const hex = ([r, g, b]: number[]) => `#${[r, g, b].map((v) => Math.round(Math.max(0, Math.min(255, v))).toString(16).padStart(2, "0")).join("")}`;

/** The text's color as it lands on the background (its alpha and the page's opacity blend it in). */
function onScreen(color: string, opacity: number, bg: number[]): string {
  const m = color.match(/rgba?\(([^)]+)\)/);
  if (!m) return hex(bg);
  const [r, g, b, a = 1] = m[1].split(/[,\s/]+/).filter(Boolean).map(Number);
  const k = Math.max(0, Math.min(1, a * opacity));
  return hex([r * k + bg[0] * (1 - k), g * k + bg[1] * (1 - k), b * k + bg[2] * (1 - k)]);
}

/**
 * Contrast of every piece of text against what is actually behind it (gradients, glows, photos, library animations):
 * at a few settled moments, the frame is captured with the text hidden and the pixels under each text are compared
 * with its color. Large text needs 3:1, smaller text 4.5:1 (WCAG); counted when it fails at most of the moments.
 */
async function checkContrast(page: Page, length: number, h: number): Promise<LayoutFinding[]> {
  const moments = CONTRAST_AT.map((f) => +(length * f).toFixed(2));
  const tally = new Map<string, { text: string; fails: Array<{ t: number; ratio: number; need: number }>; seen: number }>();
  for (const at of moments) {
    const items = (await page.evaluate(`(async () => {
      window.__player.renderSeek(${at});
      if (window.__hfWaitForSeekCompletion) await window.__hfWaitForSeekCompletion();
      return window.__lrTextInk();
    })()`)) as Ink[];
    if (!items.length) continue;
    const style = await page.addStyleTag({ content: HIDE_TEXT });
    const shot = await page.screenshot({ type: "png" });
    await style.evaluate((n) => n.remove());
    const { data, info } = await sharp(shot).removeAlpha().raw().toBuffer({ resolveWithObject: true });
    items.forEach((it) => {
      const bgs = under(data, info.width, { x: it.x, y: it.y, w: Math.min(it.w, info.width - it.x), h: Math.min(it.h, info.height - it.y) });
      if (!bgs.length) return;
      // Large text 3:1, smaller 4.5:1; text dimmed on purpose (an inactive card, a step not reached yet) 3:1.
      const need = it.size * (1080 / h) >= LARGE_TEXT_PX || it.opacity < DIMMED ? 3 : 4.5;
      // The worst of the darker, middle and lighter parts behind the text: a word can sit half on a glow.
      const ratio = Math.min(...bgs.map((bg) => contrast(onScreen(it.color, it.opacity, bg), hex(bg))));
      const s = tally.get(it.id) ?? { text: it.text, fails: [], seen: 0 };
      s.seen++;
      if (ratio < need - NOISE) s.fails.push({ t: at, ratio, need });
      tally.set(it.id, s);
    });
  }
  const out: LayoutFinding[] = [];
  for (const s of tally.values()) {
    if (s.fails.length < 2 && !(s.seen === 1 && s.fails.length === 1)) continue;
    const typical = [...s.fails].sort((a, b) => a.ratio - b.ratio)[Math.floor(s.fails.length / 2)];
    out.push({ kind: "contrast", side: "left", px: 0, ratio: +typical.ratio.toFixed(2), need: typical.need, from: s.fails[0].t, to: s.fails[s.fails.length - 1].t, text: s.text });
  }
  return out;
}

type Box ={ id: string; text: string; off: [LayoutFinding["side"], number]; clip: [LayoutFinding["side"], number]; spill: [LayoutFinding["side"], number] };

async function launch(): Promise<Browser> {
  const executablePath = browserPath();
  if (!executablePath) throw new Error("Chrome not found (set render.browserPath)");
  return puppeteer.launch({ executablePath, headless: true, args: ["--disable-gpu", "--allow-file-access-from-files", "--autoplay-policy=no-user-gesture-required"] });
}

/** Check one scene page already open in `page`'s browser. */
async function checkPage(browser: Browser, file: string, length: number, opts: { noFit?: boolean; contrast?: boolean }): Promise<LayoutFinding[]> {
  const page = await browser.newPage();
  try {
    const html = fs.readFileSync(file, "utf8");
    const w = +(html.match(/data-width="(\d+)"/)?.[1] ?? 1920);
    const h = +(html.match(/data-height="(\d+)"/)?.[1] ?? 1080);
    await page.setViewport({ width: w, height: h, deviceScaleFactor: 1 });
    if (opts.noFit) await page.evaluateOnNewDocument("window.__lrNoFit = true;");
    await page.evaluateOnNewDocument(fs.readFileSync(HF_RUNTIME_FILE, "utf8"));
    await page.goto(pathToFileURL(file).href, { waitUntil: "load", timeout: 60000 });
    await page.waitForFunction("window.__renderReady === true || !!window.__hfStartupError", { timeout: 60000 });
    await page.evaluate("Promise.all(Object.values((window.__hf && window.__hf.buildReady) || {}))");
    await page.evaluate(MEASURE);
    const seen = new Map<string, { text: string; visible: number; bad: Array<{ t: number; kind: LayoutFinding["kind"]; side: LayoutFinding["side"]; px: number }> }>();
    for (let t = 0; t < length - 0.02; t += STEP) {
      const at = +t.toFixed(2);
      const boxes = (await page.evaluate(`(async () => {
        window.__player.renderSeek(${at});
        if (window.__hfWaitForSeekCompletion) await window.__hfWaitForSeekCompletion();
        return window.__lrTextBoxes();
      })()`)) as Box[];
      for (const b of boxes) {
        const s = seen.get(b.id) ?? { text: b.text, visible: 0, bad: [] };
        s.visible++;
        if (b.off[1] > TOLERANCE) s.bad.push({ t: at, kind: "off", side: b.off[0], px: b.off[1] });
        else if (b.clip[1] > TOLERANCE) s.bad.push({ t: at, kind: "clipped", side: b.clip[0], px: b.clip[1] });
        else if (b.spill[1] > TOLERANCE) s.bad.push({ t: at, kind: "spill", side: b.spill[0], px: b.spill[1] });
        seen.set(b.id, s);
      }
    }
    const out: LayoutFinding[] = [];
    for (const s of seen.values()) {
      if (s.bad.length * STEP < MIN_SECONDS || s.bad.length < MIN_SHARE * s.visible) continue;
      // The typical overrun (median), not the worst moment: an entrance that scales in from 2x is briefly far out.
      const typical = [...s.bad].sort((a, b) => a.px - b.px)[Math.floor(s.bad.length / 2)];
      out.push({ kind: typical.kind, side: typical.side, px: Math.round(typical.px), from: s.bad[0].t, to: +(s.bad[s.bad.length - 1].t + STEP).toFixed(2), text: s.text });
    }
    if (opts.contrast !== false) out.push(...(await checkContrast(page, length, h)));
    return out;
  } finally {
    await page.close().catch(() => {});
  }
}

/**
 * Check scene pages (each `file` an index.html written for rendering, `length` its seconds). One Chrome for all,
 * in the HyperFrames queue. `noFit` turns the page's text fit off (to prove the check catches what the fit prevents).
 */
export function checkTextLayout(
  scenes: Array<{ id: string; file: string; length: number }>,
  opts: { noFit?: boolean; contrast?: boolean; signal?: AbortSignal; onDone?: (done: number, todo: number) => void; onError?: (id: string, message: string) => void } = {},
): Promise<Map<string, LayoutFinding[]>> {
  return exclusive(async () => {
    const out = new Map<string, LayoutFinding[]>();
    if (!scenes.length) return out;
    let browser = await launch();
    try {
      for (const [i, s] of scenes.entries()) {
        if (opts.signal?.aborted) throw new Error("cancelled");
        for (let attempt = 0; ; attempt++) {
          try {
            out.set(s.id, await checkPage(browser, s.file, s.length, opts));
            break;
          } catch (e) {
            // Chrome can die (out of memory, a crash): start a new one and try the page once more, so one crash
            // doesn't skip every scene after it. A page that still fails is reported, not a failed review.
            if (!browser.connected && attempt === 0) {
              await browser.close().catch(() => {});
              browser = await launch();
              continue;
            }
            opts.onError?.(s.id, `${path.basename(path.dirname(s.file))}: ${(e as Error).message}`);
            break;
          }
        }
        opts.onDone?.(i + 1, scenes.length);
      }
    } finally {
      await browser.close().catch(() => {});
    }
    return out;
  });
}

/** One sentence per finding, for the review and the assistant. */
export function describeLayout(f: LayoutFinding): string {
  const when = `${f.from.toFixed(1)}-${f.to.toFixed(1)}s`;
  if (f.kind === "off") return `text runs off the ${f.side} edge of the picture by ${f.px} px (${when}): "${f.text}" (make it smaller or shorter)`;
  if (f.kind === "contrast")
    return `text is hard to read: ${f.ratio}:1 against what is behind it, needs ${f.need}:1 (${when}): "${f.text}" (use a color that stands out from the background, or a calmer background behind it)`;
  if (f.kind === "clipped") return `text is cut off by its box on the ${f.side} by ${f.px} px (${when}): "${f.text}" (make it smaller or shorter)`;
  return `text spills out of its card on the ${f.side} by ${f.px} px (${when}): "${f.text}" (make it smaller or shorter)`;
}
