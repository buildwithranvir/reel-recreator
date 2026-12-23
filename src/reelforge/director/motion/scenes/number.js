// One number that matters. props: {value: "$1,200", label, from?: "was $4,000", icon?}
export default ({ value, label = "", from }, c) => {
  const { box, world, el, fit, at, ease, put, spring, tall, out, count, rise } = c;
  const mid = c.place === "full", hold = el("div", "abs", world);
  Object.assign(hold.style, { left: box.x + "px", width: box.w + "px", textAlign: mid ? "center" : "left" });
  if (c.clear) hold.style.textShadow = "0 4px 40px rgba(0,0,0,.45), 0 1px 3px rgba(0,0,0,.35)";
  let old = null, cut = null;
  if (from) {
    const o = el("div", "display soft", hold);
    old = el("span", "", o, from);
    Object.assign(o.style, { fontSize: "62px", marginBottom: "14px" });
    Object.assign(old.style, { position: "relative", display: "inline-block" });
    cut = el("b", "", old);
    Object.assign(cut.style, { position: "absolute", left: "-3%", width: "106%", top: "54%", height: "7px", borderRadius: "9px", background: "var(--bad)", transformOrigin: "0 50%" });
  }
  const v = el("div", "display", hold, value);
  Object.assign(v.style, { letterSpacing: "-.03em", lineHeight: 0.92, whiteSpace: "nowrap", fontVariantNumeric: "tabular-nums", color: c.clear ? "var(--ink)" : "var(--accent)" });
  const inner = v;
  fit(v, box.w, box.h * 0.6, mid ? (tall ? 400 : 460) : 260, 70);
  const l = el("div", "text", hold, label);
  Object.assign(l.style, { fontWeight: 600, marginTop: "30px" });
  fit(l, box.w, box.h * 0.26, mid ? 66 : 50, 28);
  const show = rise(l, label);
  hold.style.top = box.y + (box.h - hold.offsetHeight) / 2 + "px";
  const s = from ? 0.75 : 0.1;
  return (t) => {
    const a = spring(t, s, { dur: 0.95, bounce: 0.2 }), o = at(t, out, 0.4, ease.in);
    inner.textContent = count(value, at(t, s, 1.35, ease.out));
    put(v, { s: 0.7 + a * 0.3 + (t - s) * 0.004, y: (1 - a) * 60 - o * 40, o: at(t, s, 0.2) * (1 - o), blur: (1 - at(t, s, 0.3)) * 10 });
    if (old) {
      put(old, { y: (1 - at(t, 0.05, 0.5)) * 30, o: at(t, 0.05, 0.3) * (1 - o) });
      cut.style.transform = `scaleX(${at(t, 0.5, 0.35, ease.io)})`;
    }
    show(t, s + 0.4, { out });
  };
};
