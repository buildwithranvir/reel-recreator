// Two things side by side. props: {title?, a: {name, logo?}, b: {name, logo?}, rows: [[label, a, b, winner?: "a"|"b"]], cues?}
import { heading, icon } from "./parts.js";
export default ({ title, a, b, rows = [], cues }, c) => {
  const { box, world, el, fit, at, ease, put, spring, tall, out, dur, count } = c;
  const R = rows.slice(0, 5), head = heading(c, title), top = head.h ? head.h + 44 : 0;
  const hh = tall ? 250 : 190, gap = tall ? 18 : 14, rh = R.length ? Math.min(tall ? 184 : 132, (box.h - top - hh - 22 - gap * (R.length - 1)) / R.length) : 0;
  const used = top + hh + (R.length ? 22 + rh * R.length + gap * (R.length - 1) : 0), y0 = box.y + Math.max(0, (box.h - used) / 2);
  if (head.e) head.e.style.top = y0 + "px";
  const mid = box.x + box.w / 2, g = tall ? 20 : 26, half = Math.min(760, box.w / 2 - g / 2);
  const side = (q, k) => {
    const e = el("div", "abs card", world);
    Object.assign(e.style, { left: (k ? mid + g / 2 : mid - g / 2 - half) + "px", top: y0 + top + "px", width: half + "px", height: hh + "px", display: "flex", alignItems: "center", justifyContent: "center", gap: "26px", padding: "0 28px", flexDirection: tall ? "column" : "row" });
    const d = tall ? 100 : 100;
    icon(q.logo || q.name, d, e);
    const t = el("div", "display", e, q.name);
    t.style.whiteSpace = "nowrap";
    fit(t, half - (tall ? 40 : d + 170), 90, tall ? 60 : 74, 26);
    return e;
  };
  const A = side(a, 0), B = side(b, 1);
  const vs = el("div", "abs tap display", world, "vs");
  const vd = tall ? 88 : 96;
  Object.assign(vs.style, { left: mid - vd / 2 + "px", top: y0 + top + hh / 2 - vd / 2 + "px", width: vd + "px", height: vd + "px", borderRadius: "50%", display: "grid", placeItems: "center", fontSize: vd * 0.42 + "px", paddingBottom: ".12em", boxShadow: "0 14px 30px -8px var(--accent)" });
  const L = R.map(([label, va, vb, win], k) => {
    const e = el("div", "abs", world);
    Object.assign(e.style, { left: mid - g / 2 - half + "px", top: y0 + top + hh + 22 + k * (rh + gap) + "px", width: half * 2 + g + "px", height: rh + "px", display: "grid", gridTemplateColumns: `1fr ${tall ? 250 : 330}px 1fr`, alignItems: "stretch", gap: "12px" });
    const cell = (v, w) => {
      const q = el("div", "card display", e);
      Object.assign(q.style, { display: "grid", placeItems: "center", borderRadius: "22px", position: "relative", overflow: "hidden", minWidth: 0 });
      const fill = el("div", "tap", q);
      Object.assign(fill.style, { position: "absolute", inset: 0, transformOrigin: "50% 100%" });
      const x = el("div", "", q, String(v));
      Object.assign(x.style, { position: "relative", whiteSpace: "nowrap" });
      fit(x, (half * 2 + g - (tall ? 250 : 330) - 24) / 2 - 36, rh * 0.8, Math.min(62, rh * 0.5), 24);
      return { q, x, v, fill, w };
    };
    const ca = cell(va, win === "a");
    const m = el("div", "text soft", e, label);
    Object.assign(m.style, { alignSelf: "center", textAlign: "center", fontWeight: 600, lineHeight: 1.1 });
    fit(m, tall ? 250 : 330, rh * 0.9, tall ? 40 : 42, 24);
    const cb = cell(vb, win === "b");
    return { e, m, ca, cb };
  });
  const when = c.cues(cues, L.length, title ? 1.1 : 0.8, dur - 1.4);
  return (t) => {
    head.show(t);
    const o = at(t, out, 0.38, ease.in), s = title ? 0.3 : 0;
    const pa = spring(t, s + 0.05, { dur: 0.9, bounce: 0.16 }), pb = spring(t, s + 0.15, { dur: 0.9, bounce: 0.16 });
    put(A, { x: (1 - pa) * -220 - o * 120, o: at(t, s + 0.05, 0.25) * (1 - o) });
    put(B, { x: (1 - pb) * 220 + o * 120, o: at(t, s + 0.15, 0.25) * (1 - o) });
    put(vs, { s: Math.max(0.001, spring(t, s + 0.45, { dur: 0.7, bounce: 0.5 }) * (1 - o)), r: (1 - at(t, s + 0.45, 0.6)) * -50 });
    L.forEach((q, k) => {
      const p = spring(t, when[k], { dur: 0.8, bounce: 0.12 });
      put(q.e, { y: (1 - p) * 40, o: at(t, when[k], 0.25) * (1 - at(t, out + k * 0.02, 0.32, ease.in)) });
      for (const z of [q.ca, q.cb]) {
        z.x.textContent = count(z.v, at(t, when[k] + 0.05, 0.9));
        const f = z.w ? at(t, when[k] + 0.75, 0.42, ease.io) : 0;
        z.fill.style.transform = `scaleY(${f.toFixed(3)})`;
        z.x.style.color = f > 0.5 ? "var(--on-accent)" : "";
      }
    });
  };
};
