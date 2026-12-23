// A list that builds as it is said. props: {title?, items: ["..."] | [{text, icon?}], kind: number|check|cross|dot, cues?}
import { heading, icon } from "./parts.js";
export default ({ title, items = [], kind = "number", cues }, c) => {
  const { box, world, el, fit, at, ease, put, spring, tall, out, dur, svg } = c;
  const L = items.slice(0, 7).map((i) => (typeof i === "string" ? { text: i } : i));
  const head = heading(c, title);
  const gap = L.length > 5 ? 14 : 20, top = head.h ? head.h + 44 : 0;
  const rh = Math.min(tall ? 214 : 158, (box.h - top - gap * (L.length - 1)) / L.length);
  const used = top + rh * L.length + gap * (L.length - 1), y0 = box.y + Math.max(0, (box.h - used) / 2);
  if (head.e) head.e.style.top = y0 + "px";
  const W = Math.min(box.w, tall ? 1e4 : 1320), x0 = box.x + (head.h || c.place !== "full" ? 0 : (box.w - W) / 2);
  const rows = L.map((it, k) => {
    const r = el("div", "abs card", world);
    Object.assign(r.style, { left: x0 + "px", top: y0 + top + k * (rh + gap) + "px", width: W + "px", height: rh + "px", display: "flex", alignItems: "center", gap: rh * 0.24 + "px", padding: `0 ${rh * 0.3}px 0 ${rh * 0.2}px`, borderRadius: Math.min(30, rh * 0.24) + "px" });
    const m = el("div", "", r), d = rh * 0.62;
    Object.assign(m.style, { width: d + "px", height: d + "px", flex: "none", borderRadius: d * 0.3 + "px", display: "grid", placeItems: "center", background: kind === "cross" ? "var(--bad)" : kind === "check" ? "var(--good)" : "var(--accent)", color: "#fff" });
    let path = null;
    if (it.icon) icon(it.icon, d * 0.58, m, { plain: true });
    else if (kind === "check" || kind === "cross") {
      const s = svg("svg", { width: d * 0.62, height: d * 0.62, viewBox: "0 0 24 24", fill: "none", stroke: "#fff", "stroke-width": 3.2, "stroke-linecap": "round", "stroke-linejoin": "round" }, m);
      path = svg("path", { d: kind === "check" ? "M4 12.5l5.4 5.5L20 6.5" : "M6 6l12 12M18 6L6 18", pathLength: 1, "stroke-dasharray": 1 }, s);
    } else if (kind === "number") Object.assign(el("div", "display", m, String(k + 1)).style, { fontSize: d * 0.58 + "px", color: "var(--on-accent)" });
    else Object.assign(el("div", "", m).style, { width: d * 0.26 + "px", height: d * 0.26 + "px", borderRadius: "50%", background: "var(--on-accent)" });
    const tx = el("div", "text", r, it.text);
    Object.assign(tx.style, { flex: 1, minWidth: 0, fontWeight: 600 });
    return { r, m, tx, path };
  });
  const size = Math.min(...rows.map((q) => fit(q.tx, q.tx.clientWidth, rh * 0.8, Math.min(tall ? 60 : 64, rh * 0.42), 24)));
  rows.forEach((q) => (q.tx.style.fontSize = size + "px"));
  const when = c.cues(cues, L.length, title ? 0.55 : 0.15, dur - 1.2);
  return (t) => {
    head.show(t);
    rows.forEach((q, k) => {
      const a = spring(t, when[k], { dur: 0.85, bounce: 0.14 }), b = at(t, out + k * 0.035, 0.34, ease.in);
      // what is being said now stands out; what was said rests
      const next = when[k + 1] ?? 1e9, rest = at(t, next, 0.5, ease.soft) * 0.38;
      put(q.r, { x: (1 - a) * -70 - b * 60, o: at(t, when[k], 0.3) * (1 - b) * (1 - rest), s: 0.97 + a * 0.03 });
      put(q.m, { s: Math.max(0.001, spring(t, when[k] + 0.1, { dur: 0.7, bounce: 0.42 })) });
      if (q.path) q.path.style.strokeDashoffset = 1 - at(t, when[k] + 0.25, 0.4, ease.io);
    });
  };
};
