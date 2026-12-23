// Numbers racing. props: {title?, bars: [{name, value, show?: "87%", logo?}], best?: index, cues?}
import { heading, icon, known } from "./parts.js";
export default ({ title, bars = [], best, cues }, c) => {
  const { box, world, el, fit, at, ease, put, spring, tall, out, dur, count } = c;
  const B = bars.slice(0, 6), top0 = heading(c, title), top = top0.h ? top0.h + 50 : 0;
  const max = Math.max(...B.map((b) => +b.value || 0), 1e-9), win = best ?? -1;
  const gap = tall ? 30 : 24, lab = tall ? 56 : 0, rh = Math.min(tall ? 200 : 150, (box.h - top - gap * (B.length - 1)) / B.length);
  const used = top + rh * B.length + gap * (B.length - 1), y0 = box.y + Math.max(0, (box.h - used) / 2);
  if (top0.e) top0.e.style.top = y0 + "px";
  const nameW = tall ? box.w : Math.min(430, box.w * 0.27), x0 = tall ? box.x : box.x + nameW + 34, full = tall ? box.w : box.w - nameW - 34;
  const rows = B.map((b, k) => {
    const y = y0 + top + k * (rh + gap), bh = rh - lab;
    const n = el("div", "abs text", world);
    Object.assign(n.style, { left: box.x + "px", top: y + "px", width: nameW + "px", height: (tall ? lab : rh) + "px", display: "flex", alignItems: "center", justifyContent: tall ? "flex-start" : "flex-end", gap: "16px", fontWeight: 600, whiteSpace: "nowrap" });
    if (known(b.logo || b.name)) icon(b.logo || b.name, tall ? 40 : 50, n);
    const nx = el("div", "", n, b.name);
    fit(nx, nameW - 80, 70, tall ? 44 : 50, 24);
    const track = el("div", "abs", world);
    Object.assign(track.style, { left: x0 + "px", top: y + lab + "px", width: full + "px", height: bh + "px", borderRadius: Math.min(24, bh * 0.26) + "px", background: "color-mix(in srgb, var(--ink) 7%, transparent)" });
    const bar = el("div", "", track);
    Object.assign(bar.style, { position: "absolute", left: 0, top: 0, bottom: 0, borderRadius: "inherit", background: k === win || win < 0 ? "var(--accent)" : "color-mix(in srgb, var(--ink) 34%, var(--ground))", boxShadow: k === win ? "0 18px 40px -14px var(--accent)" : "none" });
    const v = el("div", "abs display", track, b.show ?? String(b.value));
    Object.assign(v.style, { top: 0, height: "100%", display: "flex", alignItems: "center", whiteSpace: "nowrap", fontSize: Math.min(76, bh * 0.56) + "px" });
    const vw = v.offsetWidth, share = Math.max(0.012, (+b.value || 0) / max), inside = share * full > vw + 60;
    return { n, track, bar, v, vw, share, inside, b, room: full - (inside ? 0 : vw + 26) };
  });
  const least = Math.min(...rows.map((r) => (r.inside ? full : r.room)));
  const when = c.cues(cues, B.length, title ? 0.5 : 0.15, Math.max(1, dur * 0.35));
  return (t) => {
    top0.show(t);
    rows.forEach((r, k) => {
      const g = at(t, when[k], 1.25, ease.out), o = at(t, out + k * 0.03, 0.34, ease.in), W = r.share * (rows.every((q) => q.inside) ? full : Math.max(least, full * 0.72));
      put(r.n, { x: (1 - at(t, when[k] - 0.05, 0.5)) * -30, o: at(t, when[k] - 0.05, 0.35) * (1 - o) });
      put(r.track, { o: at(t, when[k] - 0.05, 0.35) * (1 - o) });
      const now = Math.max(10, W * g);
      r.bar.style.width = now + "px";
      r.v.textContent = count(r.b.show ?? r.b.value, g);
      const ins = W > r.vw + 60;
      r.v.style.left = (ins ? Math.max(18, now - r.vw - 26) : now + 22) + "px";
      r.v.style.color = ins && now > r.vw + 40 && (k === win || win < 0) ? "var(--on-accent)" : ins && now > r.vw + 40 ? "#fff" : "var(--ink)";
      r.v.style.opacity = at(t, when[k] + 0.12, 0.3);
    });
  };
};
