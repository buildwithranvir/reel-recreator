// A key claim, large. props: {text, strong?: "words to stress", cues?: [per word]}
export default ({ text, strong = "", cues }, c) => {
  const { box, world, el, fit, at, ease, tall, out, clear } = c;
  const e = el("div", "abs display", world);
  const w = box.w * (c.place === "full" && !tall ? 0.86 : 1);
  Object.assign(e.style, { left: box.x + (box.w - w) / 2 + "px", width: w + "px", textAlign: c.place === "full" ? "center" : "left", letterSpacing: "-.045em", lineHeight: 0.98 });
  if (clear) e.style.textShadow = "0 4px 40px rgba(0,0,0,.45), 0 1px 3px rgba(0,0,0,.35)";
  const norm = (s) => s.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  const hot = new Set(strong.split(/\s+/).map(norm).filter(Boolean));
  const list = text.split(/\s+/).filter(Boolean);
  const parts = list.map((x) => {
    const b = el("span", "rise", e), i = el("i", "", b, x), h = hot.has(norm(x));
    e.append(" ");
    let bar = null;
    if (h) {
      Object.assign(b.style, { position: "relative", overflow: "visible", zIndex: 1 });
      bar = el("b", "", b);
      Object.assign(bar.style, { position: "absolute", left: "-.09em", right: "-.09em", top: ".1em", bottom: ".12em", background: "var(--accent)", borderRadius: ".13em", zIndex: -1, transformOrigin: "0 50%" });
      i.style.color = "var(--on-accent)";
      b.style.margin = "0 .06em";
    }
    return { i, bar, h };
  });
  fit(e, w, box.h * (tall ? 0.62 : 0.8), c.place === "full" ? (tall ? 190 : 230) : 150, 40);
  e.style.top = box.y + (box.h - e.offsetHeight) / 2 + "px";
  parts.forEach((p, k) => { // the bar reaches over the space to a stressed neighbour on the same line
    const n = parts[k + 1];
    if (p.h && n?.h && Math.abs(p.i.offsetTop + p.i.parentNode.offsetTop - n.i.offsetTop - n.i.parentNode.offsetTop) < 4) {
      const gap = n.i.parentNode.offsetLeft - p.i.parentNode.offsetLeft - p.i.parentNode.offsetWidth;
      p.bar.style.right = -(gap + 6) + "px";
      p.bar.style.borderTopRightRadius = p.bar.style.borderBottomRightRadius = 0;
      n.bar.style.left = "-1px";
      n.bar.style.borderTopLeftRadius = n.bar.style.borderBottomLeftRadius = 0;
    }
  });
  const when = c.cues(cues, parts.length, 0.08, Math.min(1.1, c.dur * 0.4));
  const first = parts.findIndex((p) => p.h);
  return (t) => {
    parts.forEach((p, k) => {
      const a = at(t, when[k], 0.62), b = at(t, out + k * 0.02, 0.36, ease.in);
      if (p.h) {
        const s = at(t, when[k], 0.5, ease.io);
        p.bar.style.transform = `scaleX(${s.toFixed(4)})`;
        p.i.style.opacity = at(t, when[k] + 0.14, 0.22);
        // word and bar leave as one thing, with the whole stressed phrase
        const g = at(t, out + first * 0.02, 0.3, ease.in);
        p.i.parentNode.style.opacity = (1 - g).toFixed(3);
        p.i.parentNode.style.transform = `translateY(${(-g * 40).toFixed(2)}%)`;
        p.i.style.transform = `translateY(${((1 - a) * 18).toFixed(2)}%)`;
      } else {
        p.i.style.transform = `translateY(${((1 - a) * 112 - b * 112).toFixed(2)}%)`;
        p.i.style.opacity = a > 0.001 && b < 0.999 ? 1 : 0;
      }
    });
    e.style.transform = `scale(${(1 + t * 0.006).toFixed(4)})`;
  };
};
