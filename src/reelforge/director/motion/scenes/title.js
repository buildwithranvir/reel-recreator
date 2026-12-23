// A new chapter. props: {title, number?, icon?}
import { icon } from "./parts.js";
export default ({ title, number, icon: ic }, c) => {
  const { box, world, el, fit, rise, at, ease, put, spring, tall, out, h } = c;
  const slab = el("div", "abs tap", world);
  const sw = tall ? 168 : 190;
  Object.assign(slab.style, { left: box.x + "px", width: sw + "px", height: sw + "px", borderRadius: sw * 0.24 + "px", display: "grid", placeItems: "center", boxShadow: "0 30px 60px -20px var(--accent)" });
  if (number != null) Object.assign(el("div", "display", slab, String(number)).style, { fontSize: sw * 0.62 + "px", letterSpacing: "-.05em" });
  else icon(ic || "sparkles", sw * 0.5, slab);
  const e = el("div", "abs display", world, title);
  const tx = tall ? box.x : box.x + sw + 56, tw = tall ? box.w : box.w - sw - 56;
  Object.assign(e.style, { left: tx + "px", width: tw + "px", letterSpacing: "-.045em", lineHeight: 0.98 });
  fit(e, tw, h * (tall ? 0.34 : 0.5), tall ? 150 : 170, 48);
  const show = rise(e, title), th = e.offsetHeight;
  const y = tall ? h / 2 - (th + sw + 50) / 2 : h / 2 - sw / 2;
  slab.style.top = y + "px";
  e.style.top = (tall ? y + sw + 50 : h / 2 - th / 2) + "px";
  return (t) => {
    const a = spring(t, 0.05, { dur: 0.8, bounce: 0.3 }), b = at(t, out, 0.4, ease.in);
    put(slab, { s: Math.max(0.001, a * (1 - b)), r: (1 - a) * -16 });
    show(t, 0.22, { step: 0.06, out });
  };
};
