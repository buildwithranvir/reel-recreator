// Things made of light and points, with depth: a swarm that takes the shape of any icon or word, a living core, floating layers, a field, coins, a globe.
// Each is a material, not a picture: what it stands for, how large it is, where it stands and what happens to it is thought up for every moment.
// Every one is a pure function of time: the same t draws the same picture, in any order.
import { ease, clamp, lerp, rnd, at, svg } from "../lib.js";
import { icon, known } from "./parts.js";

const TAU = Math.PI * 2;
const GOLD = Math.PI * (3 - Math.sqrt(5));
export const MATTER = ["swarm", "core", "layers", "field", "coins", "globe"];
export const SIZE = { swarm: [460, 400], core: [420, 400], layers: [460, 420], field: [620, 330], coins: [340, 400], globe: [420, 400] };

const probe = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
export const rgb = (c) => {
  probe.canvas.width = probe.canvas.height = 1;
  probe.fillStyle = "#888";
  probe.fillStyle = c.trim();
  probe.fillRect(0, 0, 1, 1);
  return [...probe.getImageData(0, 0, 1, 1).data].slice(0, 3);
};
const mix = (a, b, k) => a.map((x, i) => Math.round(lerp(x, b[i], clamp(k))));
const css = (c, a = 1) => `rgba(${c[0]},${c[1]},${c[2]},${a.toFixed(3)})`;

/** The colours of the world this stands in. */
export function inks(e) {
  const s = getComputedStyle(e), v = (n, d) => rgb(s.getPropertyValue("--" + n) || d);
  const dark = document.documentElement.dataset.mode === "dark";
  return { dark, accent: v("accent", "#2a3cff"), ink: v("ink", "#111"), soft: v("soft", "#888"), card: v("card", "#fff"), good: v("good", "#0f9d6b"), bad: v("bad", "#e0463a"), lamp: v("lamp", "#fff") };
}

/** n places on the lines of an icon, or inside the letters of a word: [x, y] around the middle, height about 1. */
function shape(what, n, host) {
  const P = [];
  if (known(what)) {
    const s = icon(what, 24, host), L = [...s.querySelectorAll("path,circle,rect,line,polyline,polygon,ellipse")], filled = s.getAttribute("fill") !== "none";
    if (filled) {
      const d = L.map((e) => e.getAttribute("d")).join(" "), area = new Path2D(d);
      for (let k = 0; P.length < n && k < n * 30; k++) {
        const x = rnd(k * 2.1) * 24, y = rnd(k * 3.7 + 9) * 24;
        if (probe.isPointInPath(area, x, y)) P.push([(x - 12) / 24, (y - 12) / 24]);
      }
    } else {
      const long = L.map((e) => e.getTotalLength?.() || 0), all = long.reduce((a, b) => a + b, 0) || 1;
      L.forEach((e, i) => {
        const m = Math.round((n * long[i]) / all);
        for (let k = 0; k < m; k++) {
          const q = e.getPointAtLength((long[i] * (k + 0.5)) / m), a = rnd(k + i * 77) * TAU, r = Math.sqrt(rnd(k * 1.7 + i)) * 0.85; // the line has a body
          P.push([(q.x + Math.cos(a) * r - 12) / 22, (q.y + Math.sin(a) * r - 12) / 22]);
        }
      });
    }
    s.remove();
  } else {
    const c = probe.canvas, f = document.documentElement.dataset.letters, name = { condensed: "Condensed", grotesk: "Grotesk", serif: "Serif", mono: "Mono" }[f] || "Display";
    c.width = 900, c.height = 260;
    let size = 230;
    probe.textAlign = "center", probe.textBaseline = "middle";
    do probe.font = `700 ${size}px "${name}", "Display", sans-serif`; while (probe.measureText(what).width > 860 && (size -= 8) > 40);
    probe.fillStyle = "#fff";
    probe.fillText(what, 450, 138);
    const D = probe.getImageData(0, 0, 900, 260).data, w = probe.measureText(what).width, fit_ = Math.max(w, 430); // one letter alone does not become a giant
    for (let k = 0; P.length < n && k < n * 40; k++) {
      const x = 450 + (rnd(k * 1.31) - 0.5) * w, y = rnd(k * 2.77 + 5) * 260;
      if (D[(Math.floor(y) * 900 + Math.floor(x)) * 4 + 3] > 128) P.push([((x - 450) / fit_) * 1.18, ((y - 130) / fit_) * 1.18]);
    }
  }
  while (P.length < n) P.push(P[P.length % Math.max(1, P.length)] || [0, 0]);
  return P.slice(0, n);
}

/** Draws one of them. q: {t0, level(t), morphs: [{t, text}], tones: [{t, good}], bursts: [t]} */
export function matter(kind, host, p, more) {
  const [W, H] = SIZE[kind], pad = 0.3, c = document.createElement("canvas"), g = c.getContext("2d");
  Object.assign(host.style, { width: W + "px", height: H + "px" });
  Object.assign(c.style, { position: "absolute", left: -pad * W + "px", top: -pad * H + "px", width: W * (1 + 2 * pad) + "px", height: H * (1 + 2 * pad) + "px", pointerEvents: "none" });
  host.appendChild(c);
  const q = { tight: false, morphs: [], tones: [], bursts: [], t0: 0, level: () => 1, more, zoom(z) { const k = Math.min(3.4, Math.max(1, z)); c.width = c.offsetWidth * k; c.height = c.offsetHeight * k; q.k = k; } };
  let col, set;
  const n = Math.round(+p.n || 0);

  const light = (x, y, r, tint, a) => { // a soft light
    if (a < 0.004 || r < 0.5) return;
    const s = g.createRadialGradient(x, y, 0, x, y, r);
    s.addColorStop(0, css(tint, a)), s.addColorStop(0.35, css(tint, a * 0.38)), s.addColorStop(1, css(tint, 0));
    g.fillStyle = s;
    g.fillRect(x - r, y - r, 2 * r, 2 * r);
  };
  const dot = (x, y, r, tint, a) => {
    if (a < 0.01) return;
    g.fillStyle = css(tint, Math.min(1, a));
    if (r < 1.3) return g.fillRect(x - r, y - r, 2 * r, 2 * r);
    g.beginPath(), g.arc(x, y, r, 0, TAU), g.fill();
  };
  const turn = (x, y, z, a, b) => { // around the upright axis, then nodding
    const X = x * Math.cos(a) + z * Math.sin(a), Z = z * Math.cos(a) - x * Math.sin(a);
    return [X, y * Math.cos(b) - Z * Math.sin(b), Z * Math.cos(b) + y * Math.sin(b)];
  };
  const main = (t) => q.tones.reduce((m, o) => mix(m, o.good ? col.good : col.bad, at(t, o.t, 0.35, ease.soft)), col.accent);
  const shock = (t) => q.tones.concat(q.morphs).reduce((s, o) => s + (t >= o.t ? Math.exp(-(t - o.t) * 4.5) : 0), 0);

  const DRAW = {
    swarm(t, A, boom) {
      const N = 2800, wideness = q.tight ? 0.42 : 1; // beside the speaker nothing flies out of its pane
      set ||= [p.icon && p.icon !== "none" && known(p.icon) && !p.text ? p.icon : p.text || p.icon, ...q.morphs.map((m) => m.text)].map((x) => ({ P: shape(x, N, host), word: !known(x) }));
      const S = set.map((s) => (s.word ? W * 0.84 : H * 0.92));
      let k = 0;
      while (k < q.morphs.length && t >= q.morphs[k].t) k++;
      const from = set[Math.max(0, k - 1)], to = set[k], mt = k ? q.morphs[k - 1].t : q.t0, hot = shock(t);
      const sway = Math.sin(t * 0.8) * (to.word ? 0.16 : 0.42), B = main(t);
      light(0, 0, H * 0.75, B, (col.dark ? 0.2 : 0.1) * A);
      for (let i = 0; i < N; i++) {
        const late = rnd(i * 5.3) * 0.55, a = at(t, mt + late, 0.95, ease.io), z0 = (rnd(i * 9.1) - 0.5) * (to.word ? 0.05 : 0.16);
        const [bx, by] = to.P[i], s1 = S[k];
        let x = bx * s1, y = by * s1, z = z0 * s1;
        const w = (1 - a) * (k ? 0.55 : 1), th = rnd(i * 3.3) * TAU + (1 - a) * 2.4, R = W * (0.3 + 0.5 * rnd(i * 7.7)) * wideness; // on its way it flies through a cloud
        const sx = k ? from.P[i][0] * S[k - 1] : Math.cos(th) * R, sy = k ? from.P[i][1] * S[k - 1] : Math.sin(th) * R * 0.7;
        x = lerp(sx, x, a) + Math.cos(th) * R * 0.5 * Math.sin(Math.PI * a) * w, y = lerp(sy, y, a) + Math.sin(th) * R * 0.4 * Math.sin(Math.PI * a) * w;
        z += (1 - a) * (rnd(i * 2.9) - 0.5) * W * 0.8;
        x += Math.sin(t * 1.7 + i) * 0.9, y += Math.cos(t * 1.4 + i * 2) * 0.9;
        const v = turn(x, y, z, sway, 0.08), f = 900 / (900 + v[2]), out = boom * (0.4 + rnd(i * 4.1)), e = Math.atan2(v[1], v[0]) + (rnd(i) - 0.5);
        const near = clamp(0.5 - v[2] / (0.3 * W)), sheen = Math.exp(-(((bx * 1.6 + by * 0.5 - ((t * 0.55) % 2.6) + 1.3) / 0.16) ** 2));
        dot(v[0] * f + Math.cos(e) * out * W * 0.7 * wideness, v[1] * f + Math.sin(e) * out * W * 0.6 + boom * boom * 120, (1.2 + 1.35 * rnd(i * 1.9)) * f * (1 + 0.3 * hot), mix(B, col.dark ? [255, 255, 255] : col.ink, 0.12 + 0.6 * sheen + 0.25 * near * rnd(i * 6)), (0.62 + 0.38 * near) * A * (0.3 + 0.7 * a * a) * (1 - boom));
      }
    },
    core(t, A, boom) {
      const N = 900, B = main(t), v = q.level(t), R = H * 0.4 * (0.93 + 0.07 * Math.sin(t * 1.9)) * (0.8 + 0.2 * at(t, q.t0, 1.2)), hot = shock(t), white = col.dark ? [255, 255, 255] : mix(B, [255, 255, 255], 0.55);
      light(0, 0, R * 1.9, B, (col.dark ? 0.34 : 0.2) * (0.35 + 0.65 * v) * A);
      light(0, 0, R * (0.62 + 0.1 * Math.sin(t * 3.1)), white, 0.85 * (0.25 + 0.75 * v) * A);
      for (let i = 0; i < N; i++) {
        const y = 1 - (2 * (i + 0.5)) / N, r = Math.sqrt(1 - y * y), th = i * GOLD, a = at(t, q.t0 + rnd(i) * 0.5, 0.9);
        const wave = 1 + 0.085 * (0.4 + v) * Math.sin(3 * th * 0.02 + y * 5 + t * 2.4) + 0.1 * hot * rnd(i * 3) + (1 - a) * (q.tight ? 0.35 : 1.4) + boom * (1 + 2 * rnd(i * 8));
        const s = turn(Math.cos(th) * r * R * wave, y * R * wave, Math.sin(th) * r * R * wave, t * 0.45, 0.35), near = clamp(0.5 - s[2] / (2 * R)), f = 1000 / (1000 + s[2]);
        dot(s[0] * f, s[1] * f, (0.9 + 1.9 * near) * f, mix(B, white, near * near * 0.7), (0.12 + 0.88 * near) * A * a * (1 - boom));
      }
      for (let o = 0; o < 3; o++) for (let k = 0; k < 46; k++) { // lights that run around it
        const a = t * (1.1 + 0.25 * o) + o * 2.1 - k * 0.028, s = turn(Math.cos(a) * R * 1.32, 0, Math.sin(a) * R * 1.32, o * 1.05, 0.42 + o * 0.38 * (o % 2 ? -1 : 1));
        dot(s[0], s[1], 2.7 * (1 - k / 46) + 0.4, k ? B : white, (1 - k / 46) * (0.3 + 0.7 * clamp(0.6 - s[2] / (2 * R))) * A * at(t, q.t0 + 0.5, 0.8) * (0.4 + 0.6 * v) * (1 - boom));
      }
    },
    layers(t, A, boom) {
      const N = clamp(n || 4, 2, 7), B = main(t), v = q.level(t) * N, open = at(t, q.t0 + 0.15, 1.2, ease.io), w = W * 0.43, d = w * 0.46, gap = Math.min(H * 0.23, (H * 0.72) / N) * lerp(0.12, 1, open), white = [255, 255, 255];
      light(0, H * 0.1, W * 0.7, B, 0.16 * A);
      for (let i = 0; i < N; i++) {
        const on = clamp(v - i), y = ((N - 1) / 2 - i) * gap + Math.sin(t * 1.3 + i * 0.7) * 4 - (boom * (i - N / 2 + 0.5) + boom * 0.3) * -190, a = at(t, q.t0 + i * 0.09, 0.5) * (1 - boom) * A, th = 11, run = Math.exp(-1.6 * (((t * 0.7) % 1.8) * N * 0.62 - i) ** 2);
        const face = (dy) => (g.beginPath(), g.moveTo(0, y - d + dy), g.lineTo(w, y + dy), g.lineTo(0, y + d + dy), g.lineTo(-w, y + dy), g.closePath());
        if (on > 0.02) light(0, y, w * 1.05, B, 0.3 * on * a);
        g.fillStyle = css(mix(col.dark ? mix(col.card, [0, 0, 0], 0.4) : mix(col.card, col.soft, 0.45), mix(B, [0, 0, 0], 0.35), on), 0.95 * a);
        g.beginPath(), g.moveTo(-w, y), g.lineTo(0, y + d), g.lineTo(w, y), g.lineTo(w, y + th), g.lineTo(0, y + d + th), g.lineTo(-w, y + th), g.closePath(), g.fill();
        const s = g.createLinearGradient(-w, y - d, w, y + d), base = mix(col.card, B, col.dark ? 0.2 : 0.1);
        s.addColorStop(0, css(mix(base, mix(B, white, 0.35), on), 0.94 * a)), s.addColorStop(1, css(mix(base, B, on * 0.92), 0.86 * a));
        face(0), (g.fillStyle = s), g.fill();
        g.lineWidth = 1.8 + run * 1.6, (g.strokeStyle = css(mix(mix(B, white, 0.25), white, col.dark ? run * 0.8 : 0), (0.5 + 0.5 * Math.max(on, run)) * a)), g.stroke();
        g.save(), face(0), g.clip(), (g.lineWidth = 1.2), (g.strokeStyle = css(on > 0.5 ? white : B, (0.16 + 0.24 * run) * a));
        for (let k = 1; k < 6; k++) { // fine lines on it, running with its sides
          const m = k / 6;
          g.beginPath(), g.moveTo(-w + w * m, y - d * m), g.lineTo(w * m, y + d - d * m), g.moveTo(-w + w * m, y + d * m), g.lineTo(w * m, y - d + d * m), g.stroke();
        }
        g.restore();
      }
    },
    field(t, A, boom) {
      const X = 34, Z = 17, B = main(t), v = q.level(t), white = col.dark ? [255, 255, 255] : mix(B, [0, 0, 0], 0.25);
      for (let j = Z - 1; j >= 0; j--) for (let i = 0; i < X; i++) {
        const id = j * X + i, come = at(t, q.t0 + (Math.abs(i - X / 2) / X) * 0.7 + j * 0.025, 0.7), order = rnd(id * 3.17), on = clamp((v - order) * 14);
        const x = (i - (X - 1) / 2) / X, z = j / Z, f = 1 / (0.62 + z * 1.5), h = Math.sin(i * 0.42 + t * 1.6) * Math.cos(j * 0.5 - t * 1.1), y = 0.36 - h * 0.05 - on * 0.06 - (1 - come) * 0.5;
        const px = x * W * 0.7 * f, py = (y * f - 0.27) * H * 1.05 + boom * (rnd(id) - 0.3) * 400;
        const r = (on > 0.5 ? 4.4 : 2.8) * f;
        if (on > 0.5 && rnd(id * 7) > 0.72) light(px, py, r * 5, B, 0.35 * A * come);
        dot(px, py, r, on > 0.02 ? mix(col.soft, mix(B, white, 0.3 * rnd(id * 2)), on) : col.soft, (0.24 + 0.76 * on) * (1 - z * 0.45) * A * come * (1 - boom));
      }
    },
    coins(t, A, boom) {
      const N = clamp(n || 7, 1, 12), B = main(t), v = q.level(t) * N, th = Math.min(34, (H * 0.68) / N), rx = W * 0.32, ry = rx * 0.34, y0 = H * 0.36, white = [255, 255, 255], deep = mix(B, [0, 0, 0], 0.42);
      light(0, y0, W * 0.75, B, 0.2 * A);
      g.fillStyle = css([0, 0, 0], 0.22 * A), g.beginPath(), g.ellipse(0, y0 + th + 8, rx * 1.15, ry * 1.1, 0, 0, TAU), g.fill();
      for (let i = 0; i < N; i++) {
        const fall = at(t, q.t0 + 0.12 + i * 0.09, 0.42, ease.in), here = clamp(v - i + 0.001), gone = 1 - here, a = clamp(fall * 6) * (1 - clamp(gone * 1.3)) * A * (1 - boom);
        if (a < 0.01) continue;
        const land = t - q.t0 - 0.54 - i * 0.09, hop = land > 0 && land < 0.3 ? Math.sin((land / 0.3) * Math.PI) * 5 : 0, side = i % 2 ? 1 : -1;
        const x = Math.sin(i * 2.4) * 5 + side * gone * gone * 210 + boom * side * 200 * rnd(i), y = y0 - i * th - (1 - fall) * H * 1.1 - hop - gone * 130;
        const s = g.createLinearGradient(x - rx, 0, x + rx, 0);
        s.addColorStop(0, css(deep, a)), s.addColorStop(0.28, css(mix(B, white, 0.42), a)), s.addColorStop(0.5, css(B, a)), s.addColorStop(1, css(mix(deep, [0, 0, 0], 0.25), a));
        g.fillStyle = s, g.beginPath(), g.ellipse(x, y + th * 0.86, rx, ry, 0, 0, Math.PI), g.lineTo(x - rx, y), g.ellipse(x, y, rx, ry, 0, Math.PI, 0, true), g.closePath(), g.fill();
        g.strokeStyle = css(deep, 0.45 * a), g.lineWidth = 1.4;
        for (let k = 1; k < 18; k++) { const b = (k / 18) * Math.PI, X = x + Math.cos(b) * rx, Y = y + Math.sin(b) * ry; g.beginPath(), g.moveTo(X, Y + 3), g.lineTo(X, Y + th * 0.8), g.stroke(); }
        const f = g.createLinearGradient(x - rx, y - ry, x + rx, y + ry);
        f.addColorStop(0, css(mix(B, white, 0.6), a)), f.addColorStop(0.55, css(mix(B, white, 0.12), a)), f.addColorStop(1, css(mix(B, [0, 0, 0], 0.12), a));
        g.fillStyle = f, g.beginPath(), g.ellipse(x, y, rx, ry, 0, 0, TAU), g.fill();
        g.strokeStyle = css(mix(B, white, 0.7), 0.8 * a), g.lineWidth = 1.6, g.stroke();
        g.strokeStyle = css(deep, 0.5 * a), g.beginPath(), g.ellipse(x, y, rx * 0.74, ry * 0.74, 0, 0, TAU), g.stroke();
      }
    },
    globe(t, A, boom) {
      const N = 1100, B = main(t), v = q.level(t), R = H * 0.45, spin = t * 0.32, white = col.dark ? [255, 255, 255] : mix(B, [0, 0, 0], 0.3), tip = 0.36;
      light(0, 0, R * 1.7, B, (col.dark ? 0.22 : 0.13) * A);
      const s0 = g.createRadialGradient(-R * 0.35, -R * 0.4, R * 0.1, 0, 0, R);
      s0.addColorStop(0, css(mix(col.card, B, 0.35), 0.9 * A * (1 - boom))), s0.addColorStop(1, css(mix(col.card, B, 0.06), 0.75 * A * (1 - boom)));
      const big = R * at(t, q.t0, 0.9);
      g.fillStyle = s0, g.beginPath(), g.arc(0, 0, big, 0, TAU), g.fill(), (g.strokeStyle = css(mix(B, white, 0.3), 0.55 * A * (1 - boom))), (g.lineWidth = 1.5), g.stroke();
      const spot = (la, lo, r = R) => turn(Math.cos(la) * Math.cos(lo) * r, -Math.sin(la) * r, Math.cos(la) * Math.sin(lo) * r, spin, tip);
      for (let i = 0; i < N; i++) {
        const y = 1 - (2 * (i + 0.5)) / N, la = Math.asin(y), lo = i * GOLD, land = Math.sin(la * 3.1 + 1.2) * Math.cos(lo * 2 + la) + 0.6 * Math.sin(lo * 3 - la * 4) > 0.12, s = spot(la, lo), near = -s[2] / R;
        if (near < 0) continue;
        dot(s[0], s[1], land ? 2.5 : 1.1, land ? mix(B, white, 0.35 * near) : col.soft, (land ? 0.35 + 0.65 * near : 0.35 * near) * A * at(t, q.t0 + 0.2 + rnd(i) * 0.6, 0.5) * (1 - boom));
      }
      const M = Math.round(3 + 6 * v);
      for (let k = 0; k < M; k++) { // something travels from place to place
        const a = [rnd(k * 3) * 1.6 - 0.7, k * 1.1 - 2.2 - spin * 0.6], b = [rnd(k * 5 + 2) * 1.6 - 0.8, a[1] + 0.9 + rnd(k * 8) * 0.8], go = (t * 0.55 + rnd(k) * 1.4) % 1.5;
        for (let m = 0; m <= 44; m++) {
          const x = m / 44, s = spot(lerp(a[0], b[0], x), lerp(a[1], b[1], x), R * (1 + 0.32 * Math.sin(x * Math.PI)));
          if (s[2] > R * 0.15) continue;
          const lit = Math.exp(-(((x - go) / 0.1) ** 2)) * (x <= go + 0.02 ? 1 : 0.2);
          dot(s[0], s[1], 1.2 + 2.6 * lit, mix(B, white, lit), (0.16 + 0.84 * lit) * A * at(t, q.t0 + 0.7 + k * 0.08, 0.5) * (1 - boom));
        }
      }
    },
  };
  q.draw = (t, o) => {
    col ||= inks(host);
    if (!q.k) q.zoom(1.5);
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, c.width, c.height);
    if (o < 0.004) return;
    g.setTransform(q.k, 0, 0, q.k, c.width / 2, c.height / 2);
    DRAW[kind](t, 1, q.bursts.reduce((m, b) => Math.max(m, at(t, b, 0.8, ease.soft)), 0));
  };
  return q;
}

/** The space behind everything: floor, dust, rings or rays, with depth. hits: moments at which it answers what happens. */
export function space(kind, world, { w, h, hits = [], mid = [0.5, 0.55] }) {
  const c = document.createElement("canvas"), g = c.getContext("2d");
  c.width = w, c.height = h;
  Object.assign(c.style, { position: "absolute", inset: 0, width: w + "px", height: h + "px", pointerEvents: "none" });
  c.dataset.loose = 1;
  world.insertBefore(c, world.firstChild);
  let col;
  const X = mid[0] * w, Y = mid[1] * h, big = Math.max(w, h);
  return (t) => {
    col ||= inks(world);
    g.clearRect(0, 0, w, h);
    const come = at(t, 0, 1.3, ease.soft), B = col.accent, k = col.dark ? 1 : 0.75, hit = hits.reduce((s, x) => s + (t >= x ? Math.exp(-(t - x) * 2.6) : 0), 0);
    if (kind === "floor") {
      const y0 = h * 0.6, F = h * 0.42, go = t * 0.22 + hits.reduce((s, x) => s + 0.35 * at(t, x, 0.9, ease.soft), 0);
      const s = g.createLinearGradient(0, y0 - h * 0.2, 0, y0 + h * 0.12);
      s.addColorStop(0, css(B, 0)), s.addColorStop(0.62, css(B, (0.2 + 0.12 * Math.min(1, hit)) * come * k)), s.addColorStop(1, css(B, 0));
      g.fillStyle = s, g.fillRect(0, y0 - h * 0.2, w, h * 0.32);
      for (let i = 0; i < 26; i++) {
        const z = (i + 1 - (go % 1)) * 0.36 + 0.25, y = y0 + F / z / 1.6;
        if (y < h + 4) (g.strokeStyle = css(B, clamp(1.15 - z * 0.12) * 0.42 * come * k)), (g.lineWidth = clamp(3 / z, 0.6, 3)), g.beginPath(), g.moveTo(0, y), g.lineTo(w, y), g.stroke();
      }
      for (let i = -24; i <= 24; i++) {
        const l = g.createLinearGradient(0, y0, 0, h);
        l.addColorStop(0, css(B, 0)), l.addColorStop(1, css(B, 0.42 * come * k));
        g.strokeStyle = l, g.lineWidth = 1.6, g.beginPath(), g.moveTo(X + i * w * 0.021, y0 + 4), g.lineTo(X + i * w * 0.16, h), g.stroke();
      }
      hits.forEach((x) => { // a light runs over the floor
        const a = (t - x) / 0.95;
        if (a < 0 || a > 1) return;
        const y = lerp(y0, h * 1.05, a * a), l = g.createLinearGradient(0, y - 60 * a - 6, 0, y + 20 * a + 4);
        l.addColorStop(0, css(B, 0)), l.addColorStop(0.7, css(B, 0.4 * (1 - a) * k)), l.addColorStop(1, css(B, 0));
        g.fillStyle = l, g.fillRect(0, y - 90, w, 130);
      });
    } else if (kind === "dust") {
      for (let i = 0; i < 230; i++) {
        const z = 0.25 + rnd(i * 3.1) * 1.2, x = (((rnd(i) * 1.3 + (t * 0.012) / z) % 1.3) - 0.15) * w, y = (((rnd(i * 7.7) * 1.3 - (t * 0.02) / z + 13) % 1.3) - 0.15) * h, r = 1.5 / z + 0.4, a = (0.1 + 0.42 * rnd(i * 5)) * come * k * (0.7 + 0.3 * Math.sin(t * 1.5 + i)) * (1 + 0.8 * Math.min(1, hit));
        g.fillStyle = css(i % 5 ? B : col.ink, clamp(a)), g.beginPath(), g.arc(x, y, r, 0, TAU), g.fill();
      }
    } else if (kind === "rings") {
      for (let i = 0; i < 8; i++) {
        const r = big * (0.13 + i * 0.085) * (0.9 + 0.1 * at(t, i * 0.06, 1.2)) * (1 + 0.025 * Math.min(1, hit)), a = (0.34 - i * 0.034) * at(t, i * 0.08, 0.8) * k;
        g.strokeStyle = css(B, a), g.lineWidth = 1.6, g.setLineDash(i % 3 === 1 ? [3, 13] : []), g.beginPath(), g.arc(X, Y, r, 0, TAU), g.stroke();
        const b = t * (0.32 - i * 0.03) * (i % 2 ? -1 : 1) + i * 1.9;
        g.setLineDash([]), (g.fillStyle = css(B, Math.min(1, a * 2.6))), g.beginPath(), g.arc(X + Math.cos(b) * r, Y + Math.sin(b) * r, 5, 0, TAU), g.fill();
      }
      hits.forEach((x) => {
        const a = (t - x) / 1.1;
        if (a > 0 && a < 1) (g.strokeStyle = css(B, 0.75 * (1 - a) ** 2 * k)), (g.lineWidth = 2 + 16 * (1 - a)), g.beginPath(), g.arc(X, Y, big * 0.62 * ease.soft(a), 0, TAU), g.stroke();
      });
    } else if (kind === "rays") {
      g.save(), g.translate(X, Y);
      for (let i = 0; i < 30; i++) {
        const a = (i / 30) * TAU + t * 0.05, wide = 0.03 + 0.05 * rnd(i * 3), far = big * (0.55 + 0.35 * rnd(i * 9)) * come, s = g.createRadialGradient(0, 0, 0, 0, 0, far);
        s.addColorStop(0, css(B, (0.26 + 0.2 * Math.min(1, hit)) * k * (0.6 + 0.4 * Math.sin(t * 1.2 + i * 2)))), s.addColorStop(1, css(B, 0));
        g.fillStyle = s, g.beginPath(), g.moveTo(0, 0), g.lineTo(Math.cos(a - wide) * far, Math.sin(a - wide) * far), g.lineTo(Math.cos(a + wide) * far, Math.sin(a + wide) * far), g.fill();
      }
      g.restore();
    }
  };
}
