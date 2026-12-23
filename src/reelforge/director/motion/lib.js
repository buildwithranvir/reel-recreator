// The animation toolkit. Every scene is a pure function of time: frame(t) draws the same picture for the same t, in any order.
export const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
export const lerp = (a, b, k) => a + (b - a) * k;
export const map = (x, a, b, c, d) => c + (d - c) * clamp((x - a) / (b - a || 1e-6));

// ---- easing. Nothing moves at a constant speed.
export const ease = {
  out: (x) => 1 - Math.pow(1 - x, 4),
  soft: (x) => 1 - Math.pow(1 - x, 2.4),
  in: (x) => x * x * x,
  io: (x) => (x < 0.5 ? 8 * x ** 4 : 1 - Math.pow(-2 * x + 2, 4) / 2),
  line: (x) => x,
};
/** 0..1 between start and start+dur. */
export const at = (t, start, dur = 0.7, e = ease.out) => e(clamp((t - start) / dur));
/** A spring that lands on 1: quick, with one small overshoot. bounce 0 (none) .. 1 */
export function spring(t, start, { dur = 0.9, bounce = 0.22 } = {}) {
  const x = (t - start) / dur;
  if (x <= 0) return 0;
  if (x >= 1.6) return 1;
  const z = 1 - bounce * 0.62, w = 9.2, d = w * Math.sqrt(Math.max(1e-4, 1 - z * z));
  return 1 - Math.exp(-z * w * x) * (Math.cos(d * x) + ((z * w) / d) * Math.sin(d * x));
}
/** Same number for the same seed: grain, jitter, streaming pauses. */
export const rnd = (n) => {
  const s = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return s - Math.floor(s);
};

// ---- elements
export function el(tag, cls = "", parent = null, html = null) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (html !== null) e.textContent = html;
  if (parent) parent.appendChild(e);
  return e;
}
const NS = "http://www.w3.org/2000/svg";
export function svg(tag, attrs = {}, parent = null) {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(e);
  return e;
}
export function put(e, { x = 0, y = 0, z = 0, s = 1, r = 0, rx = 0, ry = 0, o = 1, blur = 0 } = {}) {
  e.style.transform = `translate3d(${x.toFixed(2)}px,${y.toFixed(2)}px,${z.toFixed(1)}px) rotateX(${rx.toFixed(3)}deg) rotateY(${ry.toFixed(3)}deg) rotate(${r.toFixed(3)}deg) scale(${s.toFixed(4)})`;
  e.style.opacity = clamp(o).toFixed(3);
  e.style.filter = blur > 0.15 ? `blur(${blur.toFixed(2)}px)` : "";
}

/** Text whose words rise out of a hidden line, one after the other. Returns show(t, start, {step, out}). */
export function rise(host, text, { by = "word" } = {}) {
  host.textContent = "";
  const parts = [];
  for (const w of String(text).split(/\s+/).filter(Boolean)) {
    const box = el("span", "rise", host);
    if (by === "letter") for (const c of [...w]) parts.push(el("i", "", box, c));
    else parts.push(el("i", "", box, w));
    host.append(" ");
  }
  return Object.assign(
    (t, start, { step = 0.055, dur = 0.75, out = Infinity } = {}) => {
      parts.forEach((p, k) => {
        const a = at(t, start + k * step, dur), b = at(t, out + k * step * 0.35, 0.38, ease.in);
        p.style.transform = `translateY(${((1 - a) * 112 - b * 112).toFixed(2)}%)`;
        p.style.opacity = a > 0.001 && b < 0.999 ? 1 : 0;
      });
    },
    { parts },
  );
}

/** Make type as large as it can be inside w x h, never over max. Runs once, at build time. */
export function fit(e, w, h, max, min = 18) {
  let lo = min, hi = max;
  const ok = (s) => {
    e.style.fontSize = s + "px";
    return e.scrollWidth <= w + 1 && e.offsetHeight <= h + 1;
  };
  if (ok(hi)) return hi;
  for (let k = 0; k < 14; k++) {
    const m = (lo + hi) / 2;
    if (ok(m)) lo = m;
    else hi = m;
  }
  e.style.fontSize = lo.toFixed(2) + "px";
  return lo;
}

/** When each of n things appears: the times they are spoken, or spread over the scene. */
export function cues(given, n, from, to) {
  if (Array.isArray(given) && given.length >= n) return given.slice(0, n).map((c, k, a) => Math.max(c, k ? a[k - 1] + 0.12 : 0.05));
  const gap = n > 1 ? Math.min(0.95, (to - from) / n) : 0;
  return [...Array(n)].map((_, k) => from + k * gap);
}
/** A number written the way it was given: 1200 → 1,200; keeps decimals, signs and units. */
export function count(text, k) {
  return String(text).replace(/\d[\d,]*(\.\d+)?/g, (m, dec) => {
    const v = parseFloat(m.replace(/,/g, "")) * k;
    const n = dec ? dec.length - 1 : 0;
    const s = v.toFixed(n);
    return m.includes(",") || v >= 10000 ? s.replace(/\B(?=(\d{3})+(?!\d))/g, ",") : s;
  });
}
/** How far a text has been typed at time t: uneven, like a person. cps: letters a second. */
export function typed(text, t, start, cps = 26) {
  if (t < start) return 0;
  let left = t - start;
  const c = [...text];
  for (let k = 0; k < c.length; k++) {
    left -= (0.55 + rnd(k + text.length) * 0.9 + (/[.,!?]/.test(c[k - 1] || "") ? 3 : 0)) / cps;
    if (left < 0) return k;
  }
  return c.length;
}
