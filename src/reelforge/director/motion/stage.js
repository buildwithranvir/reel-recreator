// Sets a scene up from a job and hands the renderer window.seek(t). job: {scene, props, theme, w, h, dur, place, clear}
import * as lib from "./lib.js";
import scenes from "./scenes/index.js";

const { el, svg, at, ease, lerp } = lib;

/** Where a scene may draw. place: full | left | right | top | bottom. Upright video keeps clear of the app's own buttons. */
export function room(w, h, place) {
  const tall = h > w;
  const m = tall ? { x: 68, t: 230, b: 400 } : { x: 130, t: 96, b: 96 };
  const b = { x: m.x, y: m.t, w: w - 2 * m.x, h: h - m.t - m.b };
  if (place === "left") Object.assign(b, { x: w * 0.055, w: w * 0.305, y: h * 0.13, h: h * 0.72 });
  if (place === "right") Object.assign(b, { x: w * 0.64, w: w * 0.305, y: h * 0.13, h: h * 0.72 });
  if (place === "top") Object.assign(b, { y: 190, h: h * 0.40 - 190 });
  if (place === "bottom") Object.assign(b, { y: h * 0.52, h: h * 0.28 });
  return b;
}

window.setup = async (job) => {
  const { w, h, dur, place = "full", clear = false, theme = {} } = job;
  const root = document.documentElement;
  root.dataset.mode = theme.mode || "light";
  root.dataset.ground = clear ? "" : theme.ground || "";
  root.dataset.letters = theme.letters || "";
  if (theme.world) (root.dataset.world = theme.world), (root.dataset.falls = theme.falls);
  if (clear) root.style.setProperty("--halo", "20px"); // light must not leave the sheet of glass
  if (clear) root.dataset.clear = "1";
  for (const [k, v] of Object.entries(theme.vars || {})) root.style.setProperty("--" + k, v);
  document.getElementById("fonts").textContent = (theme.fonts || [])
    .map((f) => `@font-face{font-family:"${f.name}";src:url("${f.url}");font-weight:${f.weight}}`).join("");
  const stage = document.getElementById("stage");
  stage.textContent = "";
  stage.style.cssText = `width:${w}px;height:${h}px`;
  document.body.style.cssText = `width:${w}px;height:${h}px`;
  await Promise.all((theme.fonts || []).map((f) => document.fonts.load(`${f.weight} 40px "${f.name}"`, "Aa0")));

  let beam = null, lamps = [];
  if (!clear) {
    const g = el("div", "", stage);
    g.id = "ground";
    if (theme.world) lamps = ["a", "b"].map((k) => el("div", "lamp " + k, g)), el("div", "cloth", g);
    else beam = el("div", "beam", g);
    el("div", "edge", g);
  }
  const world = el("div", "", stage);
  world.id = "world";
  if (!clear) {
    const s = svg("svg", { id: "grain", width: w, height: h }, stage);
    const f = svg("filter", { id: "n" }, s);
    svg("feTurbulence", { type: "fractalNoise", baseFrequency: ".85", numOctaves: "2", seed: "4", stitchTiles: "stitch" }, f);
    svg("feColorMatrix", { type: "saturate", values: "0" }, f);
    svg("rect", { width: "100%", height: "100%", filter: "url(#n)" }, s);
  }
  const box = room(w, h, place);
  const make = scenes[job.scene];
  if (!make) throw new Error("no scene called " + job.scene);
  const hand = { pace: 1, size: 1, air: 1, light: 1, run: 1, ...(job.props?.plan?.hand || {}) }; // what the training may tune
  root.style.setProperty("--light", hand.light);
  const ctx = { hand, w, h, dur, box, tall: h > w && !["top", "bottom"].includes(place), wide: box.w > box.h * 1.15, place, clear, world, out: dur - 0.55, ...lib };
  const frame = await make(job.props || {}, ctx);
  await Promise.all([...document.images].map((i) => i.decode().catch(() => 0)));

  window.seek = (t) => {
    if (beam) beam.style.transform = `rotate(24deg) translateX(${(-60 + t * 16).toFixed(2)}px)`;
    // the light of a colour world wanders slowly
    lamps.forEach((e, k) => (e.style.transform = `translate(${(Math.sin(t * 0.42 + k * 2.4) * 46).toFixed(1)}px, ${(Math.cos(t * 0.36 + k * 1.7) * 30).toFixed(1)}px) scale(${(1 + 0.05 * Math.sin(t * 0.55 + k)).toFixed(4)})`));
    // a camera that is never quite still: it settles in, then drifts
    if (!clear) {
      const a = at(t, 0, 1.4, ease.soft), leave = at(t, dur - 0.5, 0.5, ease.in);
      world.style.transform = `perspective(2200px) translateZ(${(lerp(-90, 0, a) + t * 5 + leave * 50).toFixed(2)}px) rotateY(${lerp(-2.2, 0, a) + Math.sin(t * 0.5) * 0.35}deg) rotateX(${lerp(1.6, 0, a)}deg)`;
    }
    frame(t);
  };
  window.seek(0);
  return true;
};

/** What is wrong with the picture right now: text cut off or outside the frame. For the checks in motion.py. */
window.faults = () => {
  const bad = [], W = innerWidth, H = innerHeight;
  for (const e of document.querySelectorAll("#world *")) {
    if (e.closest("[data-loose]") || e.closest("svg") || !e.textContent.trim() || e.children.length) continue;
    const st = getComputedStyle(e);
    if (+st.opacity < 0.2 || st.visibility === "hidden") continue;
    const r = e.getBoundingClientRect();
    if (!r.width) continue;
    if (r.left < -2 || r.top < -2 || r.right > W + 2 || r.bottom > H + 2) bad.push(["outside", e.textContent.trim().slice(0, 40)]);
    if (parseFloat(st.fontSize) < 22) bad.push(["small", e.textContent.trim().slice(0, 40)]);
  }
  for (const e of document.querySelectorAll("[data-fits]")) if (e.scrollWidth > e.clientWidth + 2 || e.scrollHeight > e.clientHeight + 2) bad.push(["cut", e.textContent.trim().slice(0, 40)]);
  return bad;
};
