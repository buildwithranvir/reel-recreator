// How something works: parts, and arrows between them. It lays itself out.
// props: {title?, nodes: [{id, label, icon?, note?}] (2..8), links?: [[from, to, label?]], loop?: true, cues?: [per node]}
import { heading, icon } from "./parts.js";

/** Columns by distance from the start: what a part needs stands before it. */
function layers(ids, links) {
  const d = Object.fromEntries(ids.map((i) => [i, 0]));
  for (let k = 0; k < ids.length; k++)
    for (const [a, b] of links) if (ids.indexOf(a) < ids.indexOf(b)) d[b] = Math.max(d[b], d[a] + 1); // backward arrows do not move anything
  const out = [];
  for (const i of ids) (out[d[i]] ||= []).push(i);
  return out.filter(Boolean);
}

export default ({ title, nodes = [], links, loop = false, cues }, c) => {
  const { box, world, el, svg, fit, at, ease, put, spring, tall, wide, out, dur, clamp } = c;
  const N = nodes.slice(0, 8).map((n, k) => ({ id: String(n.id ?? k), label: n.label ?? String(n), icon: n.icon, note: n.note }));
  const ids = N.map((n) => n.id);
  let E = (links || ids.slice(1).map((b, k) => [ids[k], b])).map((l) => l.map(String)).filter(([a, b]) => ids.includes(a) && ids.includes(b) && a !== b);
  if (loop && N.length > 2) E.push([ids.at(-1), ids[0]]);
  const head = heading(c, title);
  const top = head.h ? head.h + 50 : 0, area = { x: box.x, y: box.y + top, w: box.w, h: box.h - top };
  let L = layers(ids, E);
  const chain = L.every((q) => q.length === 1) && !loop;
  // a long chain in a wide frame turns back like a snake; upright it runs down
  const pos = {};
  let nw, nh, stacked = false;
  const across = wide;
  const ring = loop && N.length <= 6 && N.length > 2;
  if (ring) {
    nw = Math.min(across ? 380 : 350, area.w / 3.1);
    nh = Math.min(across ? 215 : 230, area.h / 3.4);
    const rx = Math.min((area.w - nw) / 2, across ? 620 : 360), ry = (area.h - nh) / 2;
    N.forEach((n, k) => {
      const g = -Math.PI / 2 + (k / N.length) * Math.PI * 2;
      pos[n.id] = [area.x + area.w / 2 + Math.cos(g) * rx, area.y + area.h / 2 + Math.sin(g) * ry];
    });
  } else {
    if (chain && across && N.length > 4) {
      const cols = Math.ceil(N.length / 2);
      const gx = area.w / cols;
      nw = Math.min(420, gx * 0.76);
      nh = Math.min(290, area.h * 0.4);
      N.forEach((n, k) => {
        const r = Math.floor(k / cols), i = r ? cols - 1 - (k - cols) : k;
        pos[n.id] = [area.x + gx * (i + 0.5), area.y + area.h * (r ? 0.77 : 0.23)];
      });
    } else {
      if (chain && !across && N.length > 5) L = Array.from({ length: Math.ceil(N.length / 2) }, (_, r) => (r % 2 ? [ids[r * 2 + 1], ids[r * 2]] : [ids[r * 2], ids[r * 2 + 1]]).filter(Boolean));
      const deep = L.length, most = Math.max(...L.map((q) => q.length));
      const main = across ? area.w : area.h, side = across ? area.h : area.w;
      const step = Math.min(main / deep, across ? 520 : 360), sstep = side / most;
      const named = E.some((l) => l[2] && l[2] !== "undefined"); // an arrow with a name on it needs room
      nw = across ? Math.min(430, step * (named ? 0.66 : 0.79)) : Math.min(most > 1 ? 450 : 780, sstep * 0.9);
      stacked = !across && most > 1;
      nh = across ? Math.min(most > 1 ? 290 : 330, sstep * 0.8) : Math.min(most > 1 ? 260 : 210, step * (named ? 0.62 : 0.7));
      const s0 = (main - step * deep) / 2;
      L.forEach((q, i) => q.forEach((id, k) => {
        const m = s0 + step * (i + 0.5), s = side / 2 + (k - (q.length - 1) / 2) * Math.min(sstep, across ? 370 : 490);
        pos[id] = across ? [area.x + m, area.y + s] : [area.x + s, area.y + m];
      }));
    }
  }
  const flat = !across && nw > 420 && !stacked; // icon beside the words
  const S = svg("svg", { width: c.w, height: c.h, style: "position:absolute;left:0;top:0;overflow:visible" }, world);
  const cards = N.map((n) => {
    const [x, y] = pos[n.id], e = el("div", "abs card", world);
    Object.assign(e.style, { left: x - nw / 2 + "px", top: y - nh / 2 + "px", width: nw + "px", height: nh + "px", display: "flex", flexDirection: flat ? "row" : "column", alignItems: "center", justifyContent: flat ? "flex-start" : "center", gap: flat ? "26px" : "14px", padding: flat ? "0 30px" : "14px 18px" });
    const d = Math.min(nh * (flat ? 0.58 : 0.4), 124), m = el("div", "", e);
    Object.assign(m.style, { width: d + "px", height: d + "px", flex: "none", borderRadius: d * 0.3 + "px", display: "grid", placeItems: "center", background: "var(--card2)", color: "var(--ink)" });
    const ic = icon(n.icon || n.label, d * 0.58, m);
    const box2 = el("div", "", e);
    Object.assign(box2.style, { minWidth: 0, width: flat ? nw - d - 90 + "px" : nw - 36 + "px", textAlign: flat ? "left" : "center" });
    const tx = el("div", "text", box2, n.label);
    Object.assign(tx.style, { fontWeight: 650, lineHeight: 1.12 });
    let nt = null;
    if (n.note) nt = el("div", "text soft", box2, n.note);
    return { e, m, tx, nt, d, room: flat ? nh * 0.76 : nh - d - 46 };
  });
  const fs = Math.min(...cards.map((q) => fit(q.tx, q.tx.clientWidth, q.nt ? q.room * 0.6 : q.room, flat ? 58 : 56, 24)));
  cards.forEach((q) => {
    q.tx.style.fontSize = fs + "px";
    if (q.nt) q.nt.style.fontSize = Math.max(25, fs * 0.62) + "px";
  });
  // arrows leave and enter at the sides that face each other
  const edge = ([x, y], [tx, ty]) => {
    const dx = tx - x, dy = ty - y, g = 12;
    return Math.abs(dx) / nw > Math.abs(dy) / nh ? [x + Math.sign(dx) * (nw / 2 + g), y, 1, 0] : [x, y + Math.sign(dy) * (nh / 2 + g), 0, 1];
  };
  const when = c.cues(cues, N.length, title ? 0.6 : 0.2, dur - 1.7);
  const seen = Object.fromEntries(ids.map((i, k) => [i, when[k]]));
  const arrows = E.map(([a, b, label]) => {
    const p = edge(pos[a], pos[b]), q = edge(pos[b], pos[a]);
    const len = Math.hypot(q[0] - p[0], q[1] - p[1]), bend = Math.min(170, len * 0.48);
    const s = (v, w) => Math.sign(w - v) || 0;
    let c1 = [p[0] + p[2] * s(p[0], q[0]) * bend, p[1] + p[3] * s(p[1], q[1]) * bend], c2 = [q[0] - q[2] * s(p[0], q[0]) * bend, q[1] - q[3] * s(p[1], q[1]) * bend];
    if (ring) { // round the outside
      const mx = (p[0] + q[0]) / 2, my = (p[1] + q[1]) / 2, ox = mx - (area.x + area.w / 2), oy = my - (area.y + area.h / 2), k = 0.2;
      c1 = c2 = [mx + ox * k, my + oy * k];
    }
    const d = `M${p[0]} ${p[1]}C${c1} ${c2} ${q[0]} ${q[1]}`;
    const base = svg("path", { d, fill: "none", stroke: "var(--ink)", "stroke-opacity": 0.3, "stroke-width": 5, "stroke-linecap": "round" }, S);
    const tip = svg("path", { d: "M-15 -12L3 0L-15 12", fill: "none", stroke: "var(--ink)", "stroke-opacity": 0.55, "stroke-width": 5.5, "stroke-linecap": "round", "stroke-linejoin": "round" }, S);
    const total = base.getTotalLength();
    base.style.strokeDasharray = total;
    const run = [0, 1].map(() => svg("circle", { r: 9, fill: "var(--accent)" }, S));
    let tag = null;
    if (label && label !== "undefined") {
      const m = base.getPointAtLength(total / 2);
      tag = el("div", "abs text card", world, label);
      Object.assign(tag.style, { fontSize: "28px", fontWeight: 600, padding: "8px 20px", borderRadius: "99px", left: m.x + "px", top: m.y + "px", whiteSpace: "nowrap" });
      tag._o = [tag.offsetWidth / 2, tag.offsetHeight / 2];
    }
    const start = Math.max(seen[a], seen[b]) - 0.12;
    return { base, tip, total, run, tag, start, b };
  });
  const all = Math.max(...when) + 0.8;
  return (t) => {
    head.show(t);
    const bye = (k) => at(t, out + k * 0.025, 0.36, ease.in);
    cards.forEach((q, k) => {
      const a = spring(t, when[k], { dur: 0.85, bounce: 0.24 }), o = bye(k);
      const now = at(t, when[k], 0.35, ease.soft) - at(t, when[k + 1] ?? all, 0.6, ease.soft) * 0.999;
      // each time a dot arrives, the part answers with a small beat
      put(q.e, { y: (1 - a) * 46 + Math.sin(t * 0.9 + k * 1.7) * 2.2, s: (0.8 + a * 0.2) * (1 - o * 0.12), o: at(t, when[k], 0.22) * (1 - o) });
      q.m.style.background = now > 0.02 ? `color-mix(in srgb, var(--accent) ${(now * 100).toFixed(1)}%, var(--card2))` : "var(--card2)";
      q.m.style.color = now > 0.5 ? "var(--on-accent)" : "var(--ink)";
      q.m.firstChild.style.filter = now > 0.5 ? "brightness(0) invert(1)" : "";
    });
    arrows.forEach((r, k) => {
      const a = at(t, r.start, 0.6, ease.io), o = 1 - bye(k);
      r.base.style.strokeDashoffset = r.total * (1 - a);
      r.base.style.opacity = a > 0.002 ? o : 0;
      const e = r.total * a, p = r.base.getPointAtLength(e), q = r.base.getPointAtLength(Math.max(0, e - 6));
      r.tip.setAttribute("transform", `translate(${p.x} ${p.y}) rotate(${(Math.atan2(p.y - q.y, p.x - q.x) * 180) / Math.PI})`);
      r.tip.style.opacity = a > 0.05 ? o : 0;
      r.run.forEach((d, j) => {
        const u = ((t - r.start - 0.7) * 0.62 + j * 0.5 + k * 0.17) % 1, on = t > r.start + 0.8 && u >= 0;
        if (on) {
          const m = r.base.getPointAtLength(ease.io(clamp(u)) * r.total);
          d.setAttribute("cx", m.x);
          d.setAttribute("cy", m.y);
        }
        d.style.opacity = on ? Math.sin(Math.PI * clamp(u)) * o : 0;
      });
      if (r.tag) {
        const g = spring(t, r.start + 0.35, { dur: 0.6, bounce: 0.2 });
        r.tag.style.transform = `translate(${-r.tag._o[0]}px,${-r.tag._o[1]}px) scale(${Math.max(0.001, g)})`;
        r.tag.style.opacity = o;
      }
    });
  };
};
