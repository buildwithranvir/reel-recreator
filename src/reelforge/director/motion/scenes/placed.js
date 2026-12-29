// Puts things exactly where they were measured in a reel, and lets them come and go as they did there. It designs nothing: every place, colour,
// size and moment is given. props: {things: [{x, y, w, h, round, colour, colour2, a, b, come, took, go, text: [{t, x, y, w, h, colour, font}], pictures: [{image, x, y, w, h}]}]}
// Places are 0..1: of the picture for a thing, of the thing for what is in it.
export default ({ things = [] }, c) => {
  const { w, h, dur, world, el, ease, clamp, lerp } = c;
  const css = (e, o) => (Object.assign(e.style, o), e);
  const parts = [];
  const L = things.map((q) => {
    if (q.line) { // a subtitle: as wide as its words, around the middle that was measured
      const s = css(el("span", "", world, q.line), { position: "absolute", whiteSpace: "nowrap", lineHeight: 1, color: q.ink, fontFamily: `"${q.font}"`, fontSize: q.size * h + "px" });
      const g = document.createElement("canvas").getContext("2d");
      g.font = `${q.size * h}px "${q.font}"`;
      const m = g.measureText(q.line), k = g.measureText("dx"), r = g.measureText("xgp"), size = q.size * h;
      const base = size / 2 - (m.fontBoundingBoxAscent + m.fontBoundingBoxDescent) / 2 + m.fontBoundingBoxAscent, up = k.actualBoundingBoxAscent, down = r.actualBoundingBoxDescent;
      const W = m.width + 2 * (q.side || 0) * w, H = up + down + ((q.up || 0) + (q.down || 0)) * h, x = q.x * w - W / 2, y = q.y * h - (up + down) / 2 - (q.up || 0) * h;
      const e = css(el("div", "", world), { position: "absolute", left: x + "px", top: y + "px", width: W + "px", height: H + "px", borderRadius: Math.min(10, H * 0.14) + "px", background: q.colour || "none" });
      e.append(s);
      css(s, { left: (q.side || 0) * w + "px", top: (q.up || 0) * h + up - base + "px", textShadow: q.colour ? "" : `0 ${size * 0.03}px ${size * 0.12}px rgba(0,0,0,.45)` });
      return { q: { come: "cut", go: "cut", ...q }, e, W, H };
    }
    const W = q.w * w, H = q.h * h;
    const e = css(el("div", "", world), { position: "absolute", left: q.x * w + "px", top: q.y * h + "px", width: W + "px", height: H + "px", borderRadius: q.round * Math.min(W, H) + "px",
      background: q.bare ? "none" : q.colour2 && q.colour2 !== q.colour ? `linear-gradient(${q.across ? "90deg, " : ""}${q.colour}, ${q.colour2})` : q.colour, overflow: q.bare ? "visible" : "hidden" });
    for (const p of q.pictures || []) parts.push({ q, p, s: css(Object.assign(el("img", "", e), { src: p.image }), { position: "absolute", left: p.x * W + "px", top: p.y * H + "px", width: p.w * W + "px", height: p.h * H + "px" }) });
    for (const p of q.text || []) {
      const s = css(el("span", "", e, p.t), { position: "absolute", whiteSpace: "nowrap", color: p.colour, fontFamily: `"${p.font}"`, lineHeight: 1, fontSize: "100px", transformOrigin: "0 0", textShadow: q.bare ? "0 .03em .14em rgba(0,0,0,.5)" : "" });
      // the ink of the letters fills the measured place: as high as it was, and never wider than there is room
      const g = document.createElement("canvas").getContext("2d");
      g.font = `100px "${p.font}"`;
      const m = g.measureText(p.t), up = m.actualBoundingBoxAscent, down = m.actualBoundingBoxDescent, wide = m.actualBoundingBoxLeft + m.actualBoundingBoxRight;
      const room = (p.free ?? p.w) * W, size = Math.min((p.h * H) / (up + down), room / wide) * 100, k = size / 100;
      const line = m.fontBoundingBoxAscent + m.fontBoundingBoxDescent, base = 50 - line / 2 + m.fontBoundingBoxAscent; // where the letters stand in a line of 100
      const left = p.middle ? p.x * W + (p.w * W - wide * k) / 2 : p.x * W;
      parts.push({ q, p, s });
      css(s, { fontSize: size + "px", left: left + m.actualBoundingBoxLeft * k + "px", top: p.y * H + (p.h * H) / 2 + ((up - down) / 2 - base) * k + "px" });
    }
    return { q, e, W, H };
  });
  const FROM = { left: [-1, 0], right: [1, 0], up: [0, -1], down: [0, 1] };
  return (t) => {
    for (const { q, p, s } of parts) if (p.a) s.style.opacity = ease.soft(clamp((t - q.a - p.a) / 0.22)).toFixed(3); // what came later comes later
    for (const { q, e, W, H } of L) {
      const stays = q.b >= dur - 0.02;
      const inn = q.took ? clamp((t - q.a) / q.took) : t >= q.a - 1e-6 ? 1 : 0;
      const out = stays ? 0 : q.left ? clamp((t - (q.b - q.left)) / q.left) : t >= q.b - 1e-6 ? 1 : 0;
      let o = 1, s = 1, x = 0, y = 0;
      const move = (way, k) => {
        if (way === "fade") o *= k;
        else if (way === "pop") (s *= lerp(0.9, 1, k)), (o *= k > 0 ? 1 : 0);
        else if (way === "grow") (s *= lerp(0.6, 1, k)), (o *= clamp(k * 2.5));
        else if (FROM[way]) {
          const [u, v] = FROM[way];
          (x += u * (1 - k) * (u < 0 ? q.x * w + W : w - q.x * w)), (y += v * (1 - k) * (v < 0 ? q.y * h + H : h - q.y * h));
        } else o *= k >= 1 ? 1 : 0;
      };
      move(q.come, ease.soft(inn));
      if (out > 0) move(q.go, 1 - ease.in(out));
      e.style.visibility = o < 0.004 ? "hidden" : "";
      e.style.opacity = o.toFixed(3);
      e.style.transform = `translate(${x.toFixed(2)}px,${y.toFixed(2)}px) scale(${s.toFixed(4)})`;
    }
  };
};
