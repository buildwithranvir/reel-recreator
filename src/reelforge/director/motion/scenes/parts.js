// Pieces several scenes share.
import { LINE, LOGO } from "../icons.js";
import { el, svg } from "../lib.js";

/** An icon or a logo by name. Unknown names become the first letter: never an empty box. */
export function icon(name, size, parent, { color = null, plain = false } = {}) {
  const key = String(name || "").toLowerCase().replace(/[\s_]+/g, "-");
  const logo = LOGO[key.replace(/-/g, "")];
  const s = svg("svg", { width: size, height: size, viewBox: "0 0 24 24" }, parent);
  if (LINE[key]) {
    s.setAttribute("fill", "none");
    s.setAttribute("stroke", color || "currentColor");
    s.setAttribute("stroke-width", size > 60 ? 1.7 : 2);
    s.setAttribute("stroke-linecap", "round");
    s.setAttribute("stroke-linejoin", "round");
    s.innerHTML = LINE[key];
  } else if (logo) {
    const dark = document.documentElement.dataset.mode === "dark";
    const [r, g, b] = [1, 3, 5].map((k) => parseInt(logo.c.slice(k, k + 2), 16));
    const l = (0.3 * r + 0.59 * g + 0.11 * b) / 255;
    svg("path", { d: logo.d, fill: color || (plain || (dark && l < 0.3) || (!dark && l > 0.85) ? "currentColor" : logo.c) }, s);
  } else {
    const t = svg("text", { x: 12, y: 17.4, "text-anchor": "middle", "font-size": 15.5, "font-weight": 700, fill: color || "currentColor", "font-family": "Display" }, s);
    t.textContent = (String(name || "?").match(/[\p{L}\p{N}]/u) || ["?"])[0].toUpperCase();
  }
  return s;
}
export const known = (name) => {
  const k = String(name || "").toLowerCase().replace(/[\s_]+/g, "-");
  return !!(LINE[k] || LOGO[k.replace(/-/g, "")]);
};
/** A heading above a scene. Returns its height; 0 without a title. */
export function heading(ctx, title, max = ctx.tall ? 84 : 76) {
  if (!title) return { h: 0, show: () => 0 };
  const { el, box, world, rise, fit } = ctx;
  const e = el("div", "abs display", world, title);
  Object.assign(e.style, { left: box.x + "px", top: box.y + "px", width: box.w + "px" });
  fit(e, box.w, max * 2.15, max, 34);
  const show = rise(e, title);
  return { h: e.offsetHeight, e, show: (t, s = 0.1) => show(t, s, { out: ctx.out }) };
}
