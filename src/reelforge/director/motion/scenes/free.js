// A picture nobody made before: the local AI writes how it is drawn and how it moves. This file only gives it a pencil.
// props: {plan: a script (see play.js)} or {draw: "<code>", words?: [[word, seconds], ...]}. The code sees: s (the canvas, below) and nothing of the page.
import { icon } from "./parts.js";
import play from "./play.js";

const NAMES = { ink: "--ink", soft: "--soft", accent: "--accent", onaccent: "--on-accent", card: "--card", card2: "--card2", line: "--line", good: "--good", bad: "--bad", ground: "--ground" };
const NUM = { x: 0, y: 0, w: 100, h: 100, r: 0, scale: 1, scaleX: 1, scaleY: 1, rotate: 0, opacity: 1, blur: 0, draw: 1, value: 0, stroke: 0, reveal: 1 };
const MOST = 700; // things in one picture

export default ({ draw = "", plan, words = [] }, c) => {
  const { world, svg, el, ease, clamp, lerp, spring, rnd, tall, dur, out, box, place, w: W0, h: H0 } = c;
  // the AI always draws on the same paper, whatever the video's shape
  const [W, H] = place !== "full" ? [1000, Math.round((1000 * box.h) / box.w)] : tall ? [900, 1600] : [1600, 900];
  const area = place !== "full" ? box : tall ? { x: 0, y: 0, w: W0, h: H0 } : { x: 0, y: 0, w: W0, h: H0 };
  const root = svg("svg", { width: area.w, height: area.h, viewBox: `0 0 ${W} ${H}`, style: `position:absolute;left:${area.x}px;top:${area.y}px;overflow:visible` }, world);
  const defs = svg("defs", {}, root), cam = svg("g", {}, root);
  const css = getComputedStyle(document.documentElement), probe = el("i", "", document.body);
  const colour = (v) => {
    const k = String(v ?? "ink").toLowerCase().replace(/[^a-z0-9]/g, "");
    probe.style.color = "";
    probe.style.color = NAMES[k] ? css.getPropertyValue(NAMES[k]).trim() : String(v);
    const m = getComputedStyle(probe).color.match(/[\d.]+/g);
    return m ? [+m[0], +m[1], +m[2], m[3] === undefined ? 1 : +m[3]] : [20, 22, 28, 1];
  };
  const rgba = (q) => `rgba(${q.map((v, i) => (i < 3 ? Math.round(v) : +v.toFixed(3))).join(",")})`;
  const EASE = { out: ease.out, soft: ease.soft, in: ease.in, inout: ease.io, line: ease.line, spring: null, bounce: null };
  const all = [];
  let made = 0;
  const number = (v, d, what) => {
    if (v === undefined || v === null) return d;
    if (!Number.isFinite(+v)) throw new Error(`${what} must be a number, got ${JSON.stringify(v)?.slice(0, 40)}`);
    return +v;
  };

  class Thing {
    constructor(kind, o, parent) {
      if (++made > MOST) throw new Error(`too many things (${MOST} at most)`);
      this.kind = kind;
      this.base = { color: colour(o.color), line: o.outline ? colour(o.outline) : null };
      for (const k in NUM) this.base[k] = number(o[k], NUM[k], k);
      this.o = o;
      this.tw = [];
      this.g = svg("g", {}, parent);
      all.push(this);
    }
    /** move to these values. at: seconds; dur; ease: out | in | inout | soft | spring | bounce | line */
    to(goal, { at = 0, dur: d = 0.7, ease: e = "out" } = {}) {
      this.#add(goal, null, at, d, e);
      return this;
    }
    /** start from these values and arrive at where it was placed */
    from(start, { at = 0, dur: d = 0.7, ease: e = "out" } = {}) {
      this.#add(null, start, at, d, e);
      return this;
    }
    #add(goal, start, at, d, e) {
      const src = goal || start;
      at = number(at, 0, "at");
      d = Math.max(0.01, number(d, 0.7, "dur"));
      if (!(e in EASE)) e = "out";
      for (const k in src) {
        if (k === "color" || k === "outline") this.tw.push({ k: k === "color" ? "color" : "line", at, d, e, a: start ? colour(src[k]) : null, b: goal ? colour(src[k]) : null });
        else if (k in NUM) this.tw.push({ k, at, d, e, a: start ? number(src[k], 0, k) : null, b: goal ? number(src[k], 0, k) : null });
      }
      this.tw.sort((p, q) => p.at - q.at);
    }
    now(t) {
      const v = { ...this.base };
      for (const k of new Set(this.tw.map((q) => q.k))) {
        const L = this.tw.filter((q) => q.k === k);
        const mix = (a, b, x) => (Array.isArray(b) ? b.map((q, i) => lerp((a || [q, q, q, 0].slice(0, 3).concat(0))[i], q, clamp(x))) : lerp(a, b, x));
        let cur = v[k];
        if (L[0].a !== null && t < L[0].at) cur = L[0].a; // waits where it starts from
        for (const q of L) {
          if (t < q.at) break;
          const x = q.e === "spring" ? spring(t, q.at, { dur: q.d, bounce: 0.2 }) : q.e === "bounce" ? spring(t, q.at, { dur: q.d, bounce: 0.5 }) : EASE[q.e](clamp((t - q.at) / q.d));
          cur = mix(q.a ?? cur, q.b ?? this.base[k], x);
        }
        v[k] = cur;
      }
      return v;
    }
    paint(t) {
      const v = this.now(t), g = this.g;
      this.v = v;
      if (v.opacity <= 0.002) return void (g.style.display = "none");
      g.style.display = "";
      g.setAttribute("transform", `translate(${v.x.toFixed(2)} ${v.y.toFixed(2)}) rotate(${v.rotate.toFixed(2)}) scale(${(v.scale * v.scaleX).toFixed(4)} ${(v.scale * v.scaleY).toFixed(4)})`);
      g.setAttribute("opacity", clamp(v.opacity).toFixed(3));
      g.style.filter = v.blur > 0.2 ? `blur(${v.blur.toFixed(1)}px)` : this.o.shadow ? "drop-shadow(0 14px 22px rgba(16,20,34,.20))" : "";
      this.shape?.(v, t);
    }
  }

  const make = (parent, dx = 0) => {
    const s = {
      W, H, dur: +dur.toFixed(2),
      /** seconds at which a word is said (the nth time) */
      say(word, nth = 1) {
        const n = String(word).toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
        const L = words.filter(([x]) => String(x).toLowerCase().replace(/[^\p{L}\p{N}]/gu, "") === n);
        return L.length ? L[Math.min(nth, L.length) - 1][1] : 0.2;
      },
      random: (n) => rnd(n + 0.5),
      rect(o = {}) {
        const q = new Thing("rect", o, parent), e = svg("rect", {}, q.g);
        q.shape = (v) => {
          const w = Math.max(0, v.w), h = Math.max(0, v.h);
          for (const [k, n] of [["x", -w / 2], ["y", -h / 2], ["width", w], ["height", h], ["rx", Math.min(v.r, w / 2, h / 2)]]) e.setAttribute(k, n.toFixed(2));
          paint(e, v, o);
        };
        return q;
      },
      circle(o = {}) {
        const q = new Thing("circle", { r: 40, ...o }, parent), e = svg("circle", { transform: "rotate(-90)" }, q.g);
        q.shape = (v) => {
          e.setAttribute("r", Math.max(0, v.r).toFixed(2));
          paint(e, v, o);
        };
        return q;
      },
      /** any shape or line. d: an SVG path around 0,0. fill: true for a filled shape. draw 0..1 draws the line */
      path(o = {}) {
        const q = new Thing("path", { stroke: o.fill ? 0 : 8, ...o }, parent), e = svg("path", { d: String(o.d || "M0 0"), pathLength: 1 }, q.g);
        if (/NaN|undefined/.test(o.d || "")) throw new Error("path has a broken d");
        q.shape = (v) => paint(e, v, o, !o.fill);
        return q;
      },
      /** a straight or curved line between two points. bend: how far it bows out */
      line(o = {}) {
        const [x1, y1, x2, y2] = ["x1", "y1", "x2", "y2"].map((k) => number(o[k], 0, k)), b = number(o.bend, 0, "bend");
        const mx = (x1 + x2) / 2, my = (y1 + y2) / 2, l = Math.hypot(x2 - x1, y2 - y1) || 1;
        const cx = mx - ((y2 - y1) / l) * b * 2, cy = my + ((x2 - x1) / l) * b * 2;
        const q = new Thing("line", { stroke: 6, ...o, x: 0, y: 0 }, parent), e = svg("path", { d: `M${x1} ${y1}Q${cx} ${cy} ${x2} ${y2}`, pathLength: 1 }, q.g);
        const tip = o.arrow ? svg("path", { d: "M-20 -14L2 0L-20 14", fill: "none", "stroke-linecap": "round", "stroke-linejoin": "round" }, q.g) : null;
        q.shape = (v) => {
          paint(e, v, o, true);
          if (!tip) return;
          const L = e.getTotalLength(), k = clamp(v.draw), p = e.getPointAtLength(L * k), z = e.getPointAtLength(Math.max(0, L * k - 4));
          tip.setAttribute("transform", `translate(${p.x} ${p.y}) rotate(${(Math.atan2(p.y - z.y, p.x - z.x) * 180) / Math.PI})`);
          tip.setAttribute("stroke", rgba(v.color));
          tip.setAttribute("stroke-width", v.stroke);
          tip.style.opacity = k > 0.04 ? 1 : 0;
        };
        return q;
      },
      /** words. size in paper units; bold; width: wraps; value: a counting number, with {n} in the text where it goes */
      text(str, o = {}) {
        const size = number(o.size, 60, "size"), q = new Thing("text", o, parent), big = size >= 64 || o.bold;
        const e = svg("text", { "text-anchor": o.align === "left" ? "start" : o.align === "right" ? "end" : "middle", "font-size": size, "font-family": o.mono ? "Mono" : big ? "Display, Text" : "Text", "font-weight": o.mono ? 500 : big ? 700 : 600, "letter-spacing": o.mono ? 0 : big ? -0.03 * size : -0.012 * size }, q.g);
        const L = [], raw = String(str);
        const span = () => svg("tspan", { x: 0 }, e);
        if (o.width) {
          let cur = "";
          const t0 = span();
          for (const word of raw.split(/\s+/)) {
            t0.textContent = cur ? cur + " " + word : word;
            if (cur && t0.getComputedTextLength() > o.width) (L.push(cur), (cur = word));
            else cur = t0.textContent;
          }
          L.push(cur);
          t0.remove();
        } else L.push(...raw.split("\n"));
        const rows = L.map((x, i) => {
          const n = span();
          n.setAttribute("y", ((i - (L.length - 1) / 2) * size * 1.12 + size * 0.35).toFixed(1));
          n.textContent = x;
          return n;
        });
        q.size = size;
        q.str = raw;
        q.shape = (v) => {
          e.setAttribute("fill", rgba(v.color));
          if (raw.includes("{n}")) rows.forEach((n, i) => (n.textContent = L[i].replace("{n}", Number(v.value.toFixed(o.decimals || 0)).toLocaleString("en-US", { minimumFractionDigits: o.decimals || 0 }))));
          else if (v.reveal < 0.999 || q.cut) {
            let left = Math.round(clamp(v.reveal) * L.reduce((n, x) => n + x.length, 0));
            rows.forEach((n, i) => ((n.textContent = L[i].slice(0, Math.max(0, left))), (left -= L[i].length)));
            q.cut = true;
          }
        };
        return q;
      },
      icon(name, o = {}) {
        const size = number(o.size, 120, "size"), q = new Thing("icon", o, parent), hold = svg("g", { transform: `translate(${-size / 2} ${-size / 2})` }, q.g);
        const e = icon(name, size, hold);
        q.shape = (v) => (e.style.color = rgba(v.color));
        return q;
      },
      /** things that move together: g = s.group({x, y}); then g.rect(...), g.text(...); then g.to(...) */
      group(o = {}) {
        const q = new Thing("group", o, parent), inside = make(q.g);
        for (const k of ["rect", "circle", "path", "line", "text", "icon", "group"]) q[k] = inside[k];
        return q;
      },
    };
    return s;
  };
  function paint(e, v, o, open = false) {
    e.setAttribute("fill", open ? "none" : rgba(v.color));
    const sw = v.stroke || (v.line ? 4 : 0);
    e.setAttribute("stroke", sw ? rgba(open ? v.color : v.line || v.color) : "none");
    e.setAttribute("stroke-width", sw);
    if (!open && v.stroke && !v.line && !o.fill) e.setAttribute("fill", "none"); // stroke alone: an outline
    e.setAttribute("stroke-linecap", "round");
    e.setAttribute("stroke-linejoin", "round");
    if (o.dash && v.draw >= 0.999) e.setAttribute("stroke-dasharray", "0.012 0.022"), e.setAttribute("pathLength", 1);
    else if (v.draw < 0.999) {
      e.setAttribute("pathLength", 1);
      e.setAttribute("stroke-dasharray", `${clamp(v.draw).toFixed(4)} 2`);
      e.style.visibility = v.draw < 0.004 ? "hidden" : "";
    } else {
      e.removeAttribute("stroke-dasharray");
      e.style.visibility = "";
    }
  }
  const s = make(cam);
  const eye = new Thing("camera", { x: W / 2, y: H / 2 }, defs);
  s.camera = eye; // s.camera.to({x, y, scale}): looks at x, y
  const hide = ["window", "document", "globalThis", "self", "fetch", "XMLHttpRequest", "WebSocket", "Worker", "navigator", "location", "parent", "top", "Function", "importScripts", "localStorage", "indexedDB"];
  if (plan) play(s, structuredClone(plan));
  else new Function("s", ...hide, `"use strict";\n${draw}\n`)(s);
  if (all.length < 2) throw new Error("nothing was drawn");
  probe.remove();

  /** What a person would object to, in words the AI can act on. */
  const owner = new Map(all.map((q) => [q.g, q]));
  const going = (q, t) => {
    for (let e = q.g; e && e !== root; e = e.parentNode) {
      const o = owner.get(e);
      if (!o) continue;
      const a = o.now(t), b = o.now(t + 0.12);
      if (Math.abs(a.x - b.x) + Math.abs(a.y - b.y) > 3 || Math.abs(a.rotate - b.rotate) > 1 || Math.abs(a.scale - b.scale) > 0.02) return true;
    }
    const a = eye.now(t), b = eye.now(t + 0.12);
    return Math.abs(a.x - b.x) + Math.abs(a.y - b.y) > 6 || Math.abs(a.scale - b.scale) > 0.03;
  };
  window.look = (t) => {
    const bad = [], T = [];
    if (new Set(all.flatMap((q) => q.tw.map((m) => `${q.g.outerHTML.length}${m.k}${m.at}`))).size < 4) bad.push("almost nothing moves");
    for (const q of all) {
      if (q.kind !== "text" || !q.v || !q.str.trim()) continue;
      let o = 1;
      for (let e = q.g; e && e !== root; e = e.parentNode) o *= e.style?.display === "none" ? 0 : +(e.getAttribute("opacity") ?? 1);
      if (o < 0.35) continue;
      const r = q.g.getBoundingClientRect(), R = root.getBoundingClientRect(), k = W / R.width;
      const b = { x: (r.left - R.left) * k, y: (r.top - R.top) * k, w: r.width * k, h: r.height * k, s: q.str.slice(0, 30) };
      if (b.w < 1 || b.x > W || b.y > H || b.x + b.w < 0 || b.y + b.h < 0) continue; // waits outside, or has left
      if (going(q, t)) continue; // on its way: only where it rests counts
      if (b.x < 8 || b.y < 8 || b.x + b.w > W - 8 || b.y + b.h > H - 8) bad.push(`at ${t}s the text "${b.s}" leaves the picture`);
      if (b.h < 26) bad.push(`at ${t}s the text "${b.s}" is too small to read`);
      T.push(b);
    }
    for (let i = 0; i < T.length; i++) for (let j = i + 1; j < T.length; j++) {
      const a = T[i], b = T[j], x = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x), y = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
      if (x > 6 && y > Math.min(a.h, b.h) * 0.25) bad.push(`at ${t}s the texts "${a.s}" and "${b.s}" lie on top of each other`);
    }
    return bad;
  };
  return (t) => {
    const v = eye.now(t), z = Math.max(0.05, v.scale);
    cam.setAttribute("transform", `translate(${W / 2} ${H / 2}) scale(${z.toFixed(4)}) rotate(${v.rotate.toFixed(2)}) translate(${(-v.x).toFixed(2)} ${(-v.y).toFixed(2)})`);
    for (const q of all) if (q !== eye) q.paint(t);
    const bye = ease.in(clamp((t - out) / 0.45));
    root.style.opacity = (1 - bye).toFixed(3);
  };
};
