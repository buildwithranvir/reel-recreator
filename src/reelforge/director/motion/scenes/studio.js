// Builds and plays what the AI thought up for one spoken moment. The AI decides what is on screen, what is inside what, what is connected,
// and what happens to which part on which word. This file knows no finished pictures: it gives the parts their looks, their weight and their room.
// props: {plan, words: [[word, seconds], ...]}
// plan: {title: "It *forgets* you", layout, blocks: [{id, look, name, icon, size, parts: [{id, kind, text, icon, n, value}]}], links: [{from, to, look}], beats: [{word, act, on, to, value, text}]}
import { icon, known } from "./parts.js";
import { matter, space, MATTER } from "./matter.js";

const flat = (x) => String(x).toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");

export default ({ plan, words = [], corner = false }, c) => {
  const { hand, world, el, svg, ease, clamp, lerp, spring, rnd, at, count, typed, tall, dur, out, place } = c;
  let box = c.box;
  const P = structuredClone(plan);
  if (tall && ["orbit", "poster"].includes(P.layout)) P.layout = "column"; // no width to stand next to each other
  const nodes = {}, A = []; // everything that moves
  const css = (e, o) => (Object.assign(e.style, o), e);

  // ---- time: when a word is said. The nth beat on the same word takes its nth saying
  const said = (w, after = 0) => {
    const k = flat(w || "");
    if (!k) return null;
    const L = words.filter(([x]) => flat(x) === k).map((x) => x[1]);
    return L.find((x) => x >= after - 0.01) ?? L.at(-1) ?? null;
  };

  // ---- things that move: every property is a list of small moves on a clock
  const REST = { x: 0, y: 0, s: 1, r: 0, rx: 0, ry: 0, o: 1, blur: 0, dim: 0, glow: 0 };
  const SHAPE = { out: ease.out, soft: ease.soft, in: ease.in, io: ease.io, line: ease.line };
  const mover = (e, base = {}) => {
    const q = { e, base: { ...REST, ...base }, tw: {}, paint: [] };
    q.to = (goal, t, d = 0.7, z = "out") => {
      for (const k in goal) (q.tw[k] ||= []).push({ t, d, z, b: goal[k] }), q.tw[k].sort((m, n) => m.t - n.t);
      return q;
    };
    q.at = (k, t) => {
      let v = q.base[k];
      const L = q.tw[k] || [];
      for (let i = 0; i < L.length; i++) {
        const m = L[i];
        if (t < m.t) break;
        const stop = L[i + 1] ? Math.min(t, L[i + 1].t) : t; // the next move takes over from where this one had got to
        const x = m.z === "spring" ? spring(stop, m.t, { dur: m.d, bounce: 0.18 }) : m.z === "bounce" ? spring(stop, m.t, { dur: m.d, bounce: 0.45 }) : SHAPE[m.z](clamp((stop - m.t) / m.d));
        v = lerp(v, m.b, x);
      }
      return v;
    };
    q.draw = (t) => {
      const v = {};
      for (const k in q.base) v[k] = q.at(k, t);
      q.v = v;
      const o = clamp(v.o) * (1 - 0.38 * clamp(v.dim));
      e.style.visibility = o < 0.004 ? "hidden" : "";
      e.style.opacity = o.toFixed(3);
      e.style.transform = `translate(${v.x.toFixed(2)}px,${v.y.toFixed(2)}px)${Math.abs(v.rx) + Math.abs(v.ry) > 0.05 ? ` perspective(1100px) rotateX(${v.rx.toFixed(2)}deg) rotateY(${v.ry.toFixed(2)}deg)` : ""} rotate(${v.r.toFixed(2)}deg) scale(${v.s.toFixed(4)})`;
      e.style.filter = v.blur > 0.15 ? `blur(${v.blur.toFixed(1)}px)` : "";
      if ("glow" in q.tw) e.style.setProperty("--glow", clamp(v.glow).toFixed(3));
      for (const f of q.paint) f(t, v);
    };
    A.push(q);
    return q;
  };

  // ---- the headline: words come as they are spoken, one of them in the accent colour
  const T = box.w > 0 ? el("div", "st-title display", world) : null, heads = [];
  const title = String(P.title || "").trim();
  if (title) {
    let hot = false, last = 0.05;
    for (const raw of title.split(/\s+/)) {
      if (raw.startsWith("*")) hot = true;
      const w = raw.replace(/\*/g, ""), e = el("span", hot ? "hot" : "", T, w), s = said(w, last - 0.2);
      if (/\*[.,!?:]*$/.test(raw) && (raw.length > 1 || !hot)) hot = false;
      T.append(" ");
      const t0 = s !== null && s < last + 1.6 ? Math.max(last, Math.min(s - 0.12, last + (heads.length ? 0.45 : 0.3))) : last; // it goes with the speech, but never leaves the picture empty
      last = t0 + 0.09;
      heads.push(mover(e, { o: 0, y: 26, blur: 9 }).to({ o: 1, y: 0, blur: 0 }, t0, 0.55));
    }
  }

  // ---- building
  // how the things come in: the same way within one graphic, another way in the next
  const COME = {
    rise: () => ({ y: 46, s: 0.965 }), fall: () => ({ y: -54, s: 0.97 }), side: (k) => ({ x: k % 2 ? 90 : -90, s: 0.98 }),
    settle: () => ({ s: 1.13, blur: 12 }), swing: (k) => ({ ry: k % 2 ? -62 : 62, x: k % 2 ? 70 : -70, s: 0.94 }), unfold: () => ({ rx: -70, y: 40, s: 0.96 }), grow: () => ({ s: 0.9, y: 10 }),
  };
  const stage = el("div", "st-stage", world);
  const inner = el("div", `st-lay ${P.layout || "row"}${tall ? " tall" : ""}`, stage);
  const tint = (e, n) => icon(n, 24, e);
  const value = (p, d = 0) => (Number.isFinite(+p.value) ? clamp(+p.value, 0, 100) : d);

  const KIND = {
    row(e, p, q) {
      if (p.icon && p.icon !== "none") tint(el("span", "st-ic", e), p.icon);
      q.text = el("span", "st-t", e, p.text);
      q.mark = el("span", "st-mark", e);
    },
    button(e, p, q) {
      if (p.icon && p.icon !== "none") tint(el("span", "st-ic", e), p.icon);
      q.text = el("span", "st-t", e, p.text);
    },
    text(e, p, q) {
      q.text = el("span", "st-t display", e, p.text);
    },
    chips(e, p, q) {
      q.bits = String(p.text).split("|").map((x) => x.trim()).filter(Boolean).slice(0, 6).map((x) => el("span", "st-chip", e, x));
    },
    icons(e, p, q) {
      q.bits = String(p.text || p.icon).split(/[|,]/).map((x) => x.trim()).filter(Boolean).slice(0, 8).map((x) => {
        const b = el("span", "st-ic big", e);
        tint(b, x);
        return b;
      });
    },
    icon(e, p, q) {
      q.pic = el("span", "st-hero", e);
      icon(p.icon && p.icon !== "none" ? p.icon : p.text, 120, q.pic);
    },
    bubble_me: (e, p, q) => (q.text = el("span", "st-t", e, p.text)),
    bubble_ai: (e, p, q) => (q.text = el("span", "st-t", e, p.text)),
    input(e, p, q) {
      q.text = el("span", "st-t", e, p.text);
      q.type = true;
      q.caret = el("i", "caret", e);
      tint(el("span", "st-send", e), "arrow-right");
    },
    code(e, p, q) {
      q.bits = String(p.text).split("|").slice(0, 6).map((x) => el("div", "", e, x.trim() || " "));
    },
    page(e, p, q) {
      if (p.text) q.text = el("b", "", e, p.text);
      q.bits = [...Array(Math.max(3, Math.min(7, +p.n || 4)))].map((_, i) => css(el("i", "", e), { width: `${[96, 88, 93, 72, 90, 81, 60][i]}%` }));
    },
    tiles(e, p, q) {
      const n = Math.max(3, Math.min(60, Math.round(+p.n || 24))), cols = n <= 6 ? n : Math.ceil(Math.sqrt(n * 2.2));
      const g = css(el("div", "st-grid", e), { gridTemplateColumns: `repeat(${cols},1fr)` });
      q.bits = [...Array(n)].map(() => el("i", "", g));
      if (p.text) q.text = el("span", "st-t", e, p.text);
      q.fill = value(p, 100);
    },
    number(e, p, q) {
      q.num = el("span", "st-num display", e, p.text);
      q.count = true;
    },
    meter(e, p, q) {
      if (p.text) q.text = el("span", "st-t", e, p.text);
      q.pct = p.show === false ? null : el("span", "st-pct", e);
      q.bar = el("i", "", el("div", "st-bar", e));
      q.fill = value(p, 0);
    },
    ring(e, p, q) {
      const s = svg("svg", { viewBox: "0 0 120 120", width: 220, height: 220 }, e);
      svg("circle", { cx: 60, cy: 60, r: 50, class: "st-ring0" }, s);
      q.arc = svg("circle", { cx: 60, cy: 60, r: 50, class: "st-ring1", pathLength: 100, transform: "rotate(-90 60 60)" }, s);
      q.num = el("span", "st-num display", e, "");
      if (p.text) q.text = el("span", "st-t", e, p.text);
      q.fill = value(p, 0);
      q.ring = true;
    },
    wave(e, p, q) {
      q.bits = [...Array(44)].map(() => el("i", "", e));
      q.wave = true;
    },
    trend(e, p, q) {
      const up = value(p, 100) >= 50, s = svg("svg", { viewBox: "0 0 400 170", class: "st-trend" }, e);
      const d = up ? "M6 150C80 146 120 128 170 118S260 84 300 58S360 24 392 14" : "M6 18C70 26 110 30 160 62S250 96 300 128S360 150 392 154";
      svg("path", { d: d + (up ? "V168H6Z" : "V168H6Z"), class: "st-area" }, s);
      q.line = svg("path", { d, class: "st-line", pathLength: 1 }, s);
      q.area = s.firstChild;
      if (p.text) q.text = el("span", "st-t", e, p.text);
    },
  };

  // compared by length; a word as large as there is room for; a drawing that draws itself
  KIND.bars = (e, p, q) => {
    const L = String(p.text).split("|").map((x) => x.trim().match(/^(.*?)\s+(\d+)$/)).filter(Boolean).slice(0, 5), most = Math.max(...L.map((m) => +m[2]), 1);
    q.lengths = L.map((m, i) => {
      const r = el("div", "st-lane", e);
      el("span", "", r, m[1]);
      return { bar: el("i", +m[2] === most ? "most" : "", el("div", "", r)), to: Math.max(6, (100 * +m[2]) / most), i };
    });
  };
  KIND.huge = (e, p, q) => (q.text = el("span", "st-t display", e, p.text));
  KIND.draw = (e, p, q) => {
    const s = svg("svg", { viewBox: "-3 -3 106 106", width: 300, height: 300, class: "st-drawing" }, e);
    q.pen = svg("path", { d: p.text, pathLength: 1 }, s);
  };

  // things of light and points; what is written on floating layers stands next to them
  for (const kind of MATTER) KIND[kind] = (e, p, q) => {
    const names = kind === "layers" ? String(p.text || "").split("|").map((x) => x.trim()).filter(Boolean).slice(0, 7) : [];
    const n = names.length > 1 ? names.length : p.n;
    const host = el("div", "st-matter", e);
    q.matter = matter(kind, host, { ...p, n });
    q.matter.tight = !!c.clear;
    q.steps = kind === "coins" ? clamp(Math.round(+n || 7), 1, 12) : 0; // half a coin is no coin
    q.fill = kind === "swarm" ? null : value(p, 100);
    if (names.length > 1) css((q.names = el("div", "st-names", e)), { height: Math.min(420 * 0.23, (420 * 0.72) / names.length) * names.length + "px" });
    if (names.length > 1) q.bits = [...names].reverse().map((x) => el("span", "", q.names, x)); // the first one lies at the bottom
    else if (p.text && kind !== "swarm") q.text = el("span", "st-t", e, p.text);
  };

  const blocks = (P.blocks || []).slice(0, 6);
  blocks.forEach((b, i) => {
    const e = el("div", `st-block ${b.look || "card"} ${b.size || "medium"}`, inner), q = mover(e, { o: 0, blur: 7, ...COME[P.enter]?.(blocks.indexOf(b)) || COME.rise() });
    Object.assign(q, { id: b.id, kind: "block", parts: [], i, b });
    nodes[b.id] = q;
    if (b.look === "window") {
      const top = el("div", "st-top", e);
      for (let k = 0; k < 3; k++) el("i", "", top);
      q.name = el("span", "", top, b.name || "");
      if (b.icon && b.icon !== "none") tint(top, b.icon);
    } else if (b.name || (b.icon && b.icon !== "none")) {
      const h = el("div", "st-name", e);
      if (b.icon && b.icon !== "none") (q.pic = el("span", "st-ic", h)), icon(b.icon, 24, q.pic);
      if (b.name) q.name = el("span", "", h, b.name);
      if (!(b.parts || []).length) h.classList.add("only");
    }
    q.badge = el("span", "st-badge", e);
    // a thing that is only a picture carries its name on a small label below it; the label lights up with it
    if (q.name && b.look === "card" && ["row", "steps"].includes(P.layout) && !tall && !c.clear && (b.parts || []).length === 1 && ["icon", "icons", "wave", "page", "trend", "ring", "draw", "number"].includes(b.parts[0].kind) && !(b.parts[0].kind === "page" && b.parts[0].text)) {
      const h = q.name.parentNode;
      e.classList.add("tagged");
      el("div", "st-tag", e).append(q.name);
      h.remove();
    }
    // several papers lie next to each other when there is width for them
    q.side = !tall && (b.parts || []).length > 2 && b.parts.every((p) => p.kind === "page") && blocks.length < 3 && b.look !== "phone";
    if (q.side) e.classList.add("side");
    q.hold = (b.parts || []).length ? el("div", "st-in", e) : null;
    (b.parts || []).slice(0, 7).forEach((p, k) => {
      const kind = KIND[p.kind] ? p.kind : "row", pe = el("div", `st-p ${kind}`, q.hold), m = mover(pe, { o: 0, y: 22 });
      Object.assign(m, { id: p.id || b.id + (k + 1), kind, p, of: q, fill: null });
      KIND[kind](pe, p, m);
      m.badge = kind === "row" ? m.mark : el("span", "st-badge", pe);
      q.parts.push(m);
      nodes[m.id] = m;
    });
  });

  // a long name such as Biology_Notes.pdf becomes a little smaller instead of being broken in the middle
  for (const q of Object.values(nodes)) {
    if (q.kind === "block" || !q.text) continue;
    const e = q.e, was = parseFloat(getComputedStyle(e).fontSize);
    q.text.style.overflowWrap = "normal";
    if (q.kind === "text" && !/\s/.test(q.p.text.trim())) q.text.style.whiteSpace = "nowrap"; // one word, such as a channel name, is never broken
    for (let f = was; (e.scrollWidth > e.clientWidth + 1 || e.offsetWidth > e.parentNode.clientWidth + 1) && f > was * 0.45; ) e.style.fontSize = (f *= 0.94) + "px";
    q.text.style.overflowWrap = "";
  }

  // ---- arranging: the hub stands in the middle, its friends on both sides
  if (P.layout === "hub" && blocks.length > 2) {
    const L = el("div", "st-side", inner), R = el("div", "st-side", inner), [hub, ...rest] = blocks.map((b) => nodes[b.id].e);
    inner.append(L, hub, R);
    rest.forEach((e, k) => (k % 2 ? R : L).append(e));
    if (rest.length === 1) R.remove();
  }
  // room and arrangement are chosen together: every way of placing the blocks is tried in every room, the one that lets them be largest wins.
  // When the speaker sits in the lower right corner the rooms are: above that window, beside it, or in the middle clear of it
  const ways = [[P.layout, ""]], few = blocks.length;
  if (!tall && few > 1 && ["row", "column", "steps"].includes(P.layout)) {
    if (few > 3) ways.push(["grid", few > 4 ? "repeat(3, max-content)" : "repeat(2, max-content)"]);
    else if (P.layout !== "steps") ways.push([P.layout === "row" ? "column" : "row", ""]);
    if (few === 3 && corner) ways.push(["grid", "repeat(2, max-content)"]);
  }
  // narrower cards are taller, so they can use a picture that is only full at the top
  const wides = !c.clear && !tall && few > 1 ? ["", "470px", "370px"] : [""];
  const set = ([way, cols], wide = "") => {
    wide ? inner.style.setProperty("--wide", wide) : inner.style.removeProperty("--wide");
    inner.classList.remove(...ways.map((q) => q[0]));
    inner.classList.add(way);
    inner.style.gridTemplateColumns = cols;
  };
  // a narrow card must not break a word in the middle, nor let anything stick out
  const whole = () => {
    inner.classList.add("strict");
    const ok = [...inner.querySelectorAll(".st-t, .st-name span, .st-p, .st-in")].every((e) => e.scrollWidth <= e.clientWidth + 1 || !e.clientWidth);
    inner.classList.remove("strict");
    return ok;
  };
  const loud = place === "full" && { start: 190, end: 128 }[P.screen]; // the title of a start or an end screen is what the screen is about
  const edge = 316, head = title ? (loud ? loud * 1.6 : 150) : 0;
  const rooms = corner && !tall && place === "full"
    ? [{ ...box, h: c.h - edge - box.y, k: 1 }, { ...box, w: c.w - edge - 20 - box.x, k: 0.97 }, { ...box, x: edge + 20, w: c.w - 2 * edge - 40, k: 1.06 }]
    : [{ ...box, k: 1 }];
  if (["orbit", "poster"].includes(P.layout)) ways.length = 1;
  if (hand.air !== 1) inner.style.gap = parseFloat(getComputedStyle(inner).rowGap) * hand.air + "px " + parseFloat(getComputedStyle(inner).columnGap) * hand.air + "px";
  if (few) {
    const top = (tall ? 2.4 : 2.3) * hand.size, tries = ways.flatMap((way, i) => wides.flatMap((wide, n) => {
      set(way, wide);
      if (wide && !whole()) return [];
      return rooms.map((r) => ({ way, wide, r, big: Math.min(r.w / inner.offsetWidth, (r.h - head) / inner.offsetHeight, top) * r.k * (i ? 0.87 : 1) * (1 - 0.03 * n) }));
    }));
    const best = tries.reduce((m, n) => (n.big > m.big ? n : m));
    set(best.way, best.wide);
    box = best.r;
  } else if (rooms[2]) box = rooms[2];
  // how large it may be: it fills the room it has, whatever is in it
  const th = title ? T.offsetHeight : 0;
  css(T, { left: box.x + "px", top: box.y + "px", width: box.w + "px" });
  if (title) {
    let f = Math.round((loud ? loud * (tall ? 0.8 : 1) : tall ? 92 : place === "full" ? 92 : 68) * (document.documentElement.dataset.letters === "condensed" ? 1.2 : 1));
    T.style.fontSize = f + "px";
    while (f > 40 && (T.offsetHeight > (loud ? Math.min(f * 2.3, box.h * 0.38) : f * 2.3) || T.scrollWidth > box.w + 1)) T.style.fontSize = (f -= 4) + "px";
  }
  const gap = tall ? 90 : 56, room = { x: box.x, y: box.y + (title ? T.offsetHeight + gap : 0), w: box.w, h: box.h - (title ? T.offsetHeight + gap : 0) };
  const most = (tall ? 2.4 : 2.3) * hand.size; // nothing is blown up further than this
  // height that is left over goes into the cards: more air between their lines, instead of an empty strip below them
  if (few && !c.clear) {
    const w0 = inner.offsetWidth, z = Math.min(room.w / w0, most);
    for (let k = 2.4; k > 1; k -= 0.1) {
      inner.style.setProperty("--airy", k.toFixed(2));
      if (inner.offsetHeight * z <= room.h && inner.offsetWidth <= w0 + 1) break;
      inner.style.removeProperty("--airy");
    }
  }
  const iw = inner.offsetWidth, ih = inner.offsetHeight, Z = blocks.length ? Math.min(room.w / iw, room.h / ih, most) : 1;
  const free = Math.max(0, room.h - ih * Z), lift = title && free > 60 ? free * 0.42 : free / 2; // what is left over goes above the headline too, so that the whole stands in the middle
  css(stage, { left: room.x + (room.w - iw * Z) / 2 + "px", top: room.y + (title ? free / 2 - 0 : lift) + "px", width: iw + "px", height: ih + "px", transform: `scale(${Z})` });
  if (title) T.style.top = box.y + free / 2 + (blocks.length ? 0 : (box.h - T.offsetHeight) / 2 - free / 2) + "px";

  // ---- over the footage everything lies on one sheet of dark glass, so that it can be read on any wall
  let glass = null;
  if (c.clear && (title || blocks.length)) {
    const g = tall ? 40 : 34, top = title ? T.offsetTop : room.y + free / 2, h = (title ? T.offsetHeight + gap : 0) + ih * Z, w = Math.max(title ? Math.min(box.w, T.scrollWidth) : 0, iw * Z);
    glass = el("div", "st-glass", null);
    world.insertBefore(glass, world.firstChild);
    css(glass, { left: box.x + (box.w - Math.max(w, box.w * 0.8)) / 2 - g + "px", top: top - g + "px", width: Math.max(w, box.w * 0.8) + 2 * g + "px", height: h + 2 * g + "px" });
  }

  // ---- the space behind: a huge see-through word, and a floor, dust, rings or rays
  let depth = null, giant = null;
  const hits = [];
  if (!c.clear && place === "full") {
    if (["floor", "dust", "rings", "rays"].includes(P.space)) depth = space(P.space, world, { w: c.w, h: c.h, hits, mid: [(room.x + room.w / 2) / c.w, (room.y + room.h / 2) / c.h] });
    const word = String(P.behind || "").trim().slice(0, 14);
    if (word) {
      giant = el("div", "st-behind display", null, word);
      giant.dataset.loose = 1;
      world.insertBefore(giant, stage);
      css(giant, { left: 0, width: c.w + "px", fontSize: "400px" });
      const s = el("span", "", null, word);
      giant.textContent = "", giant.append(s);
      css(giant, { fontSize: Math.min(tall ? 420 : 620, (400 * c.w * 0.93) / s.offsetWidth) + "px" });
      css(giant, { top: room.y + room.h * 0.52 - giant.offsetHeight / 2 + "px" });
    }
  }
  for (const q of Object.values(nodes)) if (q.matter) q.matter.zoom(Z * 1.4);

  // ---- where everything lies at rest, measured once
  const base = stage.getBoundingClientRect(), k0 = base.width / iw || 1;
  for (const id in nodes) {
    const r = nodes[id].e.getBoundingClientRect(), v = nodes[id].base;
    nodes[id].r = { w: r.width / k0 / v.s, h: r.height / k0 / v.s };
  }
  const rect = (q) => {
    let x = 0, y = 0;
    for (let e = q.e; e && e !== stage; e = e.offsetParent) (x += e.offsetLeft), (y += e.offsetTop);
    return { x, y, w: q.e.offsetWidth, h: q.e.offsetHeight, cx: x + q.e.offsetWidth / 2, cy: y + q.e.offsetHeight / 2 };
  };
  for (const id in nodes) nodes[id].at0 = rect(nodes[id]);

  // ---- what happens when
  const beats = (P.beats || []).slice(0, 14).filter((b) => nodes[b.on]);
  let prev = 0;
  for (const b of beats) {
    const s = said(b.word, prev - 0.3);
    b.t = Math.min(dur - 1.1, Math.max(s === null ? prev + 0.5 : s - 0.08, 0.25));
    prev = b.t;
  }
  beats.sort((m, n) => m.t - n.t);
  for (const b of beats) if (["send", "burst", "shock", "good", "bad", "change", "fill"].includes(b.act)) hits.push(b.t + (b.act === "send" ? 0.85 : 0));
  // coming in: on its own "show" beat, else with its block; a block without one comes in with the first ones
  const first = (id) => beats.find((b) => b.act === "show" && b.on === id)?.t;
  const used = (q) => Math.min(...[q, ...(q.parts || [])].flatMap((m) => beats.filter((b) => (b.on === m.id && b.act !== "show") || b.to === m.id).map((b) => b.t)), Infinity);
  let n0 = 0;
  const early = blocks.map((b) => nodes[b.id]).filter((q) => first(q.id) === undefined);
  if (blocks.length && !early.length) early.push(nodes[beats.find((b) => b.act === "show" && nodes[b.on].kind === "block")?.on] || nodes[blocks[0].id]);
  for (const b of blocks) {
    const q = nodes[b.id], own = first(b.id), kids = q.parts.map((m) => first(m.id)).filter((x) => x !== undefined);
    let t = early.includes(q) ? 0.15 + 0.16 * n0++ : own;
    t = Math.min(t, Math.max(0.1, Math.min(used(q), ...kids) - 0.45)); // it is there before something happens to it
    q.t0 = t;
    q.to({ o: 1, blur: 0 }, t, 0.45 * hand.pace, "soft").to({ x: 0, y: 0, s: 1, rx: 0, ry: 0 }, t, 0.95 * hand.pace, "spring");
    let k = 0;
    for (const m of q.parts) {
      const s = first(m.id);
      m.t0 = s === undefined ? t + 0.22 + 0.09 * k++ : Math.max(s, t + 0.15);
      m.t0 = Math.min(m.t0, Math.max(t + 0.1, used(m) - 0.3));
      m.to({ o: 1 }, m.t0, 0.35 * hand.pace, "soft").to({ y: 0 }, m.t0, 0.8 * hand.pace, "spring");
      if (m.kind.startsWith("bubble")) m.base.s = 0.9, m.to({ s: 1 }, m.t0, 0.7, "spring");
    }
  }

  // ---- lines between things
  const net = svg("svg", { class: "st-net", width: iw, height: ih }, null);
  stage.insertBefore(net, inner);
  const wires = [];
  // what is seen of a thing: one without a box is only as wide as what stands in it, and a line must not end in empty space
  const seen = (q) => {
    const L = q.kind === "block" && q.b?.look === "bare" ? (q.parts || []).map((m) => m.at0).filter((r) => r && r.w > 0) : [];
    if (!L.length) return q.at0;
    const x = Math.min(...L.map((r) => r.x)) - 10, y = q.at0.y, w = Math.max(...L.map((r) => r.x + r.w)) + 10 - x, h = q.at0.h;
    return { x, y, w, h, cx: x + w / 2, cy: y + h / 2 };
  };
  const wire = (from, to, look, t) => {
    const a = nodes[from], b = nodes[to];
    if (!a || !b || a === b || a.of === b || b.of === a) return null;
    const old = wires.find((w) => (w.a === a && w.b === b) || (w.a === b && w.b === a));
    if (old) return old;
    const p = seen(a), q = seen(b), dx = q.cx - p.cx, dy = q.cy - p.cy;
    const side = Math.abs(dx) - (p.w + q.w) / 2 >= Math.abs(dy) - (p.h + q.h) / 2;
    const s = side ? [p.cx + (Math.sign(dx) * p.w) / 2, p.cy] : [p.cx, p.cy + (Math.sign(dy) * p.h) / 2], e = side ? [q.cx - (Math.sign(dx) * q.w) / 2, q.cy] : [q.cx, q.cy - (Math.sign(dy) * q.h) / 2];
    if (side && Math.abs(s[1] - e[1]) < Math.min(p.h, q.h) * 0.4) s[1] = e[1] = p.h < q.h ? s[1] : e[1]; // straight when it can be
    const m = side ? [(s[0] + e[0]) / 2, s[1], (s[0] + e[0]) / 2, e[1]] : [s[0], (s[1] + e[1]) / 2, e[0], (s[1] + e[1]) / 2];
    const d = `M${s}C${m[0]} ${m[1]} ${m[2]} ${m[3]} ${e}`, g = svg("g", {}, net);
    const w = { a, b, look, t, path: svg("path", { d, class: "st-wire", pathLength: 1 }, g), dots: [], ends: [s, e].map(([cx, cy]) => svg("circle", { cx, cy, r: 5.5, class: "st-end" }, g)) };
    w.long = w.path.getTotalLength();
    if (look === "flow") for (let k = 0; k < 3; k++) w.dots.push(svg("circle", { r: 4.5, class: "st-dot" }, g));
    wires.push(w);
    return w;
  };
  for (const l of P.links || []) if (nodes[l.from] && nodes[l.to]) wire(l.from, l.to, l.look, Math.max(nodes[l.from].t0, nodes[l.to].t0) + 0.35);

  // ---- the beats
  const top = el("div", "st-over", stage); // things on their way fly above everything
  const pulse = (q, t, k = 1) => q.to({ s: 1 + 0.045 * k }, t, 0.13, "out").to({ s: 1 }, t + 0.13, 0.6, "spring");
  const badge = (q, t, good) => {
    const e = el("i", good ? "good" : "bad", q.badge);
    icon(good ? "check" : "x", 24, e);
    const m = mover(e, { s: 0, o: 0 }).to({ o: 1 }, t, 0.08).to({ s: 1 }, t, 0.6, "bounce");
    for (const o of q.badges || []) o.to({ s: 0, o: 0 }, t, 0.2);
    (q.badges ||= []).push(m);
    q.paint.push((x) => (x >= t ? (q.e.dataset.tone = good ? "good" : "bad") : (q.badges[0] === m || q.badges.indexOf(m) === 0) && delete q.e.dataset.tone));
  };
  const fly = (e, a, b, t, d = 0.75, more = {}) => {
    const bow = Math.min(90, Math.hypot(b.cx - a.cx, b.cy - a.cy) * 0.16);
    const m = mover(e, { x: a.cx, y: a.cy, o: 0, s: more.s0 ?? 0.6 });
    m.to({ o: 1 }, t, 0.12).to({ s: 1 }, t, 0.3).to({ x: b.cx }, t + 0.06, d, "io").to({ o: 0, s: more.s1 ?? 0.5 }, t + d - 0.02, 0.16, "in");
    m.to({ y: lerp(a.cy, b.cy, 0.5) - bow }, t + 0.06, d / 2, "soft").to({ y: b.cy }, t + 0.06 + d / 2, d / 2, "in");
    return m;
  };
  const gone = (q, t) => {
    // what stood after it in the same block moves up into its place
    const L = q.of ? q.of.parts : [];
    if (!q.of || q.left) return; // it can only leave once
    const k = L.indexOf(q), next = L[k + 1], way = q.of.side ? "x" : "y", step = next ? next.at0[way] - q.at0[way] : 0;
    q.left = true;
    q.shift = q.shift || 0;
    for (const m of L.slice(k + 1)) if (!m.left) (m.up = (m.up || 0) - step), m.to({ [way]: m.up }, t + 0.32, 0.7, "io");
    // and the box closes around what is still in it, from both sides, so that its middle stays where it was
    const still = L.filter((m) => !m.left).length, less = still ? (step || (q.of.side ? q.at0.w : q.at0.h) + 15) : 0;
    if (less) (q.of.less ||= []).push({ t: t + 0.32, d: less });
  };
  let lit = null;
  const looks = []; // where the camera goes close
  beats.forEach((b, i) => {
    const q = nodes[b.on], to = nodes[b.to], t = Math.max(b.t, b.act === "show" ? 0 : q.t0 + 0.35);
    const v = Number.isFinite(+b.value) ? +b.value : null, y0 = q.up || 0;
    switch (b.act) {
      case "show": return;
      case "focus": {
        const all = Object.values(nodes), near = new Set([q, q.of, ...(q.parts || [])]);
        for (const m of all) if (m.kind === "block" ? !near.has(m) : m.of === q.of && q.of && m !== q) m.to({ dim: 1 }, t, 0.45, "soft");
        for (const m of near) if (m) m.to({ dim: 0 }, t, 0.3, "soft");
        if (lit && lit !== q) lit.to({ glow: 0 }, t, 0.4, "soft");
        q.to({ glow: 1 }, t, 0.45, "soft");
        lit = q;
        const nextLook = beats.slice(i + 1).find((x) => !near.has(nodes[x.on]) || (nodes[x.on] === q && ["drop", "hide", "move_into", "burst"].includes(x.act)) || (x.to && !near.has(nodes[x.to])));
        if (nextLook) for (const m of all) m.to({ dim: 0 }, Math.max(t + 0.5, nextLook.t - 0.2), 0.4, "soft");
        else for (const m of all) m.to({ dim: 0 }, Math.max(t + 1.6, out - 1.3), 0.5, "soft"); // at the end the whole picture is seen once more
        return pulse(q, t);
      }
      case "good": case "bad": for (const m of [q, ...(q.parts || [])]) if (m.matter) m.matter.tones.push({ t, good: b.act === "good" }); if (!q.matter && !(b.act && q.b?.look === "bare" && (q.parts || []).some((m) => m.matter))) badge(q, t, b.act === "good"); if (b.act === "bad") for (let k = 0; k < 6; k++) q.to({ x: (k % 2 ? -1 : 1) * 9 * (1 - k / 6) }, t + k * 0.06, 0.06, "io"); q.to({ x: 0 }, t + 0.36, 0.1); return b.act === "good" ? pulse(q, t) : null;
      case "shake": for (let k = 0; k < 9; k++) q.to({ x: (k % 2 ? -1 : 1) * 12 * (1 - k / 9), r: (k % 2 ? 1 : -1) * 0.8 * (1 - k / 9) }, t + k * 0.06, 0.06, "io"); return q.to({ x: 0, r: 0 }, t + 0.54, 0.1);
      case "fill": case "empty": {
        const L = q.fill !== null && q.fill !== undefined ? [q] : (q.parts || []).filter((m) => m.fill !== null && m.fill !== undefined);
        for (const m of L) (m.fills ||= []).push({ t, v: v ?? (b.act === "fill" ? 100 : 0) });
        return L.length ? null : pulse(q, t);
      }
      case "drop": { // loses its hold and falls out of the picture
        const s = i % 2 ? -1 : 1;
        q.e.classList.add("st-loose");
        q.to({ x: s * 30, r: s * 5 }, t, 0.25, "in").to({ y: y0 + (ih - q.at0.y) + 420 / Z }, t + 0.18, 0.75, "in").to({ x: s * 130, r: s * 26 }, t + 0.25, 0.75, "line").to({ o: 0 }, t + 0.72, 0.2);
        return gone(q, t);
      }
      case "burst": { // breaks into points of light and is gone
        const L = [q, ...(q.parts || [])].filter((m) => m.matter);
        for (const m of L) m.matter.bursts.push(t);
        q.e.classList.add("st-loose");
        if (L.length && q.matter) q.to({ o: 0 }, t + 0.7, 0.15);
        else {
          const cv = el("canvas", "", top), pad = 260, g = cv.getContext("2d"), a = q.at0, N = Math.round(clamp((a.w * a.h) / 190, 160, 900)), ink = getComputedStyle(world).getPropertyValue("--accent");
          cv.width = (a.w + 2 * pad) * 1.5, cv.height = (a.h + 2 * pad) * 1.5;
          css(cv, { position: "absolute", left: a.x - pad + "px", top: a.y - pad + "px", width: a.w + 2 * pad + "px", height: a.h + 2 * pad + "px" });
          mover(cv).paint.push((x) => {
            const k = (x - t) / 1.05;
            g.clearRect(0, 0, cv.width, cv.height);
            if (k <= 0 || k >= 1) return;
            g.fillStyle = ink;
            for (let j = 0; j < N; j++) {
              const u = rnd(j * 1.3), v = rnd(j * 2.9), e = ease.soft(k), th = Math.atan2(v - 0.5, (u - 0.5) * (a.w / a.h)) + (rnd(j * 7) - 0.5) * 0.9, far = pad * 0.95 * e * (0.25 + 0.75 * rnd(j * 5));
              const r = (1.6 + 3.4 * rnd(j * 3)) * (1 - k);
              g.globalAlpha = (1 - k) * (0.5 + 0.5 * rnd(j));
              g.beginPath(), g.arc((pad + u * a.w + Math.cos(th) * far) * 1.5, (pad + v * a.h + Math.sin(th) * far + 60 * k * k) * 1.5, r * 1.5, 0, 6.3), g.fill();
            }
            g.globalAlpha = 1;
          });
          q.to({ s: 1.06 }, t, 0.09, "out").to({ o: 0, s: 1.14, blur: 14 }, t + 0.07, 0.2, "soft");
        }
        return gone(q, t);
      }
      case "shock": { // a ring of light runs out of it over the whole picture
        const e = el("i", "st-shock", top), a = q.at0;
        css(e, { left: a.cx + "px", top: a.cy + "px" });
        mover(e).paint.push((x) => {
          const k = clamp((x - t) / 0.95), r = ease.soft(k) * (c.clear ? Math.min(iw, ih) * 0.5 : Math.max(iw, ih) * 0.95);
          css(e, { width: 2 * r + "px", height: 2 * r + "px", margin: `${-r}px`, opacity: k > 0 && k < 1 ? (0.75 * (1 - k) ** 1.6).toFixed(3) : 0, borderWidth: (2 + 12 * (1 - k)).toFixed(1) + "px" });
        });
        return pulse(q, t, 1.7);
      }
      case "hide": q.to({ o: 0, s: 0.94, blur: 8 }, t, 0.4, "in"); return gone(q, t);
      case "strike": {
        const e = el("i", "st-strike", q.e);
        q.paint.push((x) => (e.style.transform = `scaleX(${at(x, t, 0.4).toFixed(3)})`));
        return q.to({ dim: 0.55 }, t + 0.15, 0.4, "soft");
      }
      case "send": if (to) { // a piece of it travels to the other one, along the line when there is one
        const up = (m) => m.of || m, known_ = wires.find((w) => [w.a, w.b].map(up).includes(up(q)) && [w.a, w.b].map(up).includes(up(to)));
        const w = known_ || wire(q.id, to.id, "line", Math.max(q.t0, to.t0) + 0.2), e = el("div", "st-packet", top);
        if (b.text) e.textContent = b.text;
        else icon(q.p?.icon && q.p.icon !== "none" ? q.p.icon : q.b?.icon && q.b.icon !== "none" ? q.b.icon : "file-text", 34, e);
        if (w) {
          const back = up(w.a) !== up(q), m = mover(e, { o: 0, s: 0.5 }).to({ o: 1, s: 1 }, t, 0.25).to({ o: 0, s: 0.5 }, t + 0.86, 0.16, "in");
          m.paint.push((x) => {
            const k = ease.io(clamp((x - t - 0.08) / 0.82)), z = w.path.getPointAtLength(w.long * (back ? 1 - k : k));
            css(e, { left: z.x + "px", top: z.y + "px" });
          });
        } else fly(e, q.at0, to.at0, t, 0.85);
        to.to({ glow: 1 }, t + 0.85, 0.15).to({ glow: 0 }, t + 1.25, 0.7, "soft");
        return pulse(to, t + 0.88);
      } return pulse(q, t);
      case "move_into": if (to) {
        const a = q.at0, d = to.at0, n = q.v ? 0 : 0;
        q.e.classList.add("st-loose");
        q.to({ x: d.cx - a.cx + n }, t, 0.7, "io").to({ y: d.cy - a.cy }, t, 0.7, "io").to({ s: 0.2 }, t, 0.5, "io").to({ o: 0 }, t + 0.42, 0.2); // small before it arrives, so that it never lies over the words there
        if (q.of) gone(q, t);
        to.to({ glow: 1 }, t + 0.66, 0.12).to({ glow: 0 }, t + 1.1, 0.7, "soft");
        return pulse(to, t + 0.68, 1.4);
      } return;
      case "copies": { // the same again and again, fanned out behind it
        const n = Math.max(2, Math.min(6, Math.round(v || 4)));
        for (let k = n; k >= 1; k--) {
          const e = q.e.cloneNode(true), a = q.at0;
          e.classList.add("st-ghost");
          css(e, { left: a.x + "px", top: a.y + "px", width: a.w + "px", height: a.h + "px" });
          stage.insertBefore(e, net);
          mover(e, { o: 0 }).to({ o: Math.max(0.16, 0.85 - k * 0.14) }, t + k * 0.09, 0.15).to({ x: k * Math.min(34, a.w * 0.09), y: -k * Math.min(26, a.h * 0.12), s: 1 - k * 0.025 }, t + k * 0.09, 0.8, "spring");
        }
        return pulse(q, t);
      }
      case "change": { // turns into something else on the spot
        const M = [q, ...(q.parts || [])].find((m) => m.kind === "swarm");
        if (M && b.text) return M.matter.morphs.push({ t, text: b.text });
        const name = q.text || q.num || q.name;
        if (b.text && name) (q.swaps ||= []).push({ t, e: name, text: b.text });
        else if (b.text && q.pic && known(b.text)) (q.swaps ||= []).push({ t, e: q.pic, icon: b.text });
        return pulse(q, t + 0.16);
      }
      case "press": { // a mouse comes in, clicks, and light runs out of the thing
        const a = q.at0, e = el("div", "st-mouse", top), x = a.cx + a.w * 0.24, y = a.cy + a.h * 0.16;
        e.innerHTML = '<svg viewBox="0 0 24 24" width="100%" height="100%"><path d="M5 2.5 L5 19 L9.4 15.2 L12.1 21.4 L15 20.1 L12.3 14.1 L18 13.6 Z" fill="#fff" stroke="#111" stroke-width="1.3" stroke-linejoin="round"/></svg>';
        const from = Math.max(0.1, t - 0.75);
        css(e, { left: x + "px", top: y + "px" });
        mover(e, { o: 0, x: 300, y: 230 }).to({ o: 1 }, from, 0.2).to({ x: 0, y: 0 }, from, t - from, "io").to({ s: 0.8 }, t - 0.02, 0.09, "io").to({ s: 1 }, t + 0.1, 0.35, "spring").to({ o: 0 }, t + 1.2, 0.35, "in");
        for (let k = 0; k < 2; k++) {
          const r = css(el("i", "st-ring-out", top), { left: a.cx + "px", top: a.cy + "px", width: a.w + "px", height: a.h + "px" });
          mover(r, { o: 0, s: 1 }).to({ o: 0.9 }, t + 0.04 + k * 0.13, 0.05).to({ s: 1.5 + k * 0.35 }, t + 0.04 + k * 0.13, 0.8, "out").to({ o: 0 }, t + 0.2 + k * 0.13, 0.6, "soft");
        }
        q.to({ s: 0.9 }, t, 0.09, "io").to({ s: 1.06 }, t + 0.1, 0.5, "spring");
        return q.to({ glow: 1 }, t + 0.05, 0.2, "soft");
      }
      case "zoom_to": return c.clear ? pulse(q, t, 1.4) : looks.push({ t, q });
      case "spin": return q.to({ r: 360 }, t, 0.9, "io");
      case "float": return q.paint.push((x) => { if (x > t) q.e.style.translate = `0 ${(Math.sin((x - t) * 2.1) * 9 * clamp((x - t) / 0.8)).toFixed(2)}px`; });
      case "grow": return q.to({ s: 1.16 }, t, 0.9, "spring");
      case "shrink": return q.to({ s: 0.72 }, t, 0.7, "io").to({ dim: 0.5 }, t, 0.6, "soft");
    }
  });
  for (const b of blocks) {
    const q = nodes[b.id];
    if (!q.less || b.look === "bare" || b.look === "phone") continue;
    const h = q.side ? q.at0.w : q.at0.h, [size, m1, m2] = q.side ? ["width", "marginLeft", "marginRight"] : ["height", "marginTop", "marginBottom"];
    css(q.e, { boxSizing: "border-box", ...(q.side ? { minWidth: 0, maxWidth: "none" } : { alignSelf: "center" }) });
    q.paint.push((t) => {
      const d = Math.min(h * 0.75, q.less.reduce((s, m) => s + m.d * at(t, m.t, 0.7, ease.io), 0));
      css(q.e, { [size]: `${(h - d).toFixed(1)}px`, [m1]: `${(d / 2).toFixed(1)}px`, [m2]: `${(d / 2).toFixed(1)}px` });
    });
  }
  const from = 0.1; // the second look of a changed text
  const swap = (q, t) => {
    for (const e of new Set(q.swaps.map((s) => s.e))) {
      e.dataset.was ??= e.textContent;
      const L = q.swaps.filter((s) => s.e === e), done = L.filter((s) => t >= s.t + 0.16).at(-1), near = L.find((s) => t >= s.t && t < s.t + 0.45);
      const text = done ? done.text : e.dataset.was;
      if (done?.icon ? e.dataset.ic !== done.icon : e.textContent !== text && !L[0].icon) {
        if (done?.icon) (e.textContent = ""), icon(done.icon, 24, e), (e.dataset.ic = done.icon);
        else e.textContent = text;
      }
      const k = near ? (t < near.t + 0.16 ? (t - near.t) / 0.16 : 1 - (t - near.t - 0.16) / 0.29) : 0;
      css(e, { filter: k > 0.02 ? `blur(${(k * 9).toFixed(1)}px)` : "", opacity: (1 - k * 0.75 + from * 0).toFixed(3) });
    }
  };

  // ---- the living parts
  const level = (q, t) => {
    let v = 0;
    const L = [{ t: q.t0 + 0.1, v: q.fill }, ...(q.fills || [])];
    for (const f of L) v = lerp(v, q.steps ? (Math.round((f.v / 100) * q.steps) / q.steps) * 100 : f.v, at(t, f.t, f.d || 1.15, ease.io));
    q.runs = L.some((f) => f.d && t > f.t && t < f.t + f.d);
    return v;
  };
  for (const q of Object.values(nodes)) for (const f of q.fills || []) { // it runs while it is talked about, until the next thing happens
    const next = beats.find((b) => b.t > f.t + 0.3)?.t ?? out - 0.3;
    f.d = clamp(next - f.t + 0.15, 1.15, 2.8 * hand.run);
  }
  const only = Object.values(nodes).filter((q) => q.type).length === 1; // one cursor blinks, never four
  for (const id in nodes) {
    const q = nodes[id];
    if (q.kind === "block") continue;
    if (q.matter) {
      q.matter.t0 = q.t0;
      q.matter.level = (t) => (q.fill === null ? 1 : level(q, t) / 100);
      q.paint.push((t, v) => q.matter.draw(t, clamp(v.o) * (q.of.v ? clamp(q.of.v.o) : 1)));
      if (q.bits) q.bits.forEach((b, i, L) => mover(b, { o: 0, x: 26 }).to({ o: 1, x: 0 }, q.t0 + 0.5 + (L.length - 1 - i) * 0.16, 0.6, "out"));
    }
    if (q.bar) q.paint.push((t) => {
      const v = level(q, t);
      q.bar.style.width = v.toFixed(2) + "%";
      q.e.dataset.full = v > 97 ? 1 : 0;
      q.e.dataset.runs = q.runs ? 1 : 0;
      if (q.pct) q.pct.textContent = q.p.value || q.fills ? "" : "";
    });
    if (q.ring) q.paint.push((t) => {
      const v = level(q, t);
      q.arc.setAttribute("stroke-dasharray", `${v.toFixed(2)} 200`);
      q.num.textContent = Math.round(v) + "%";
    });
    if (q.kind === "tiles") q.paint.push((t) => {
      const n = q.bits.length, v = (level(q, t) / 100) * n;
      q.bits.forEach((b, i) => {
        const on = clamp(v - i);
        b.style.setProperty("--on", on.toFixed(2));
        b.style.transform = `scale(${(0.86 + 0.14 * on + (on > 0 && on < 1 ? 0.12 : 0)).toFixed(3)})`;
      });
    });
    if (q.lengths) q.paint.push((t) => q.lengths.forEach((b) => (b.bar.style.width = (b.to * at(t, q.t0 + 0.15 + b.i * 0.16, 1.1, ease.io)).toFixed(2) + "%")));
    if (q.pen) q.paint.push((t) => q.pen.setAttribute("stroke-dasharray", `${at(t, q.t0 + 0.05, 1.4, ease.io).toFixed(4)} 2`));
    if (q.count) q.paint.push((t) => { if (!q.swaps) q.num.textContent = count(q.p.text, at(t, q.t0 + 0.05, 1.2, ease.soft)); });
    if (q.type) q.paint.push((t) => {
      const cps = Math.max(24, [...q.p.text].length / 1.5), n = typed(q.p.text, t, q.t0 + 0.25, cps);
      if (!q.swaps) q.text.textContent = [...q.p.text].slice(0, n).join("");
      q.caret.style.opacity = n < [...q.p.text].length ? (n || only ? 1 : 0) : only && t % 1 < 0.55 ? 1 : 0;
    });
    if (q.kind === "bubble_ai") {
      const L = q.p.text.split(/(\s+)/);
      q.text.textContent = "";
      const S = L.map((x) => el("span", "", q.text, x));
      q.paint.push((t) => { if (!q.swaps) S.forEach((s, k) => (s.style.opacity = at(t, q.t0 + 0.2 + k * 0.035, 0.25, ease.line).toFixed(2))); });
      q.S = S;
    }
    if (q.wave) q.paint.push((t) => q.bits.forEach((b, i) => (b.style.height = `${(8 + 92 * Math.abs(Math.sin(i * 0.9 + t * 3.1) * Math.sin(i * 0.23 + t * 1.3 + 1)) * Math.sin(((i + 1) / 45) * 3.14)).toFixed(1)}%`)));
    if (q.line) q.paint.push((t) => {
      const k = at(t, q.t0 + 0.1, 1.5, ease.io);
      q.line.setAttribute("stroke-dasharray", `${k.toFixed(4)} 2`);
      q.area.style.opacity = (k * 0.9).toFixed(3);
    });
    if (q.kind === "chips" || q.kind === "icons" || q.kind === "code" || q.kind === "page") q.bits.forEach((b, i) => mover(b, { o: 0, y: 14 }).to({ o: 1 }, q.t0 + 0.1 + i * 0.1, 0.3).to({ y: 0 }, q.t0 + 0.1 + i * 0.1, 0.7, "spring"));
  }
  // ---- the picture stays in balance: when something comes or goes, what is there moves to the middle and uses the room
  const pan = mover(el("div"), {}), whenOut = (q) => Math.min(...beats.filter((b) => b.on === q.id && ["hide", "drop", "move_into", "burst"].includes(b.act)).map((b) => b.t + 0.3), Infinity);
  const life = blocks.map((b) => {
    const q = nodes[b.id], ends = q.parts.map(whenOut), bare = b.look === "bare" && !b.name && ends.length;
    return { q, a: q.t0, z: Math.min(whenOut(q), bare ? Math.max(...ends) : Infinity) };
  });
  const middle = (t) => {
    const L = life.filter((x) => x.a <= t + 0.05 && x.z > t).map((x) => {
      const r = x.q.at0, d = x.q.b.look === "bare" || x.q.b.look === "phone" ? 0 : (x.q.less || []).reduce((s, m) => s + (m.t <= t + 0.01 ? m.d : 0), 0);
      return x.q.side ? { x: r.x + d / 2, y: r.y, w: r.w - d, h: r.h } : { x: r.x, y: r.y + d / 2, w: r.w, h: r.h - d };
    });
    if (!L.length) return null;
    const x0 = Math.min(...L.map((r) => r.x)), x1 = Math.max(...L.map((r) => r.x + r.w)), y0 = Math.min(...L.map((r) => r.y)), y1 = Math.max(...L.map((r) => r.y + r.h));
    const near = title ? gap * 0.4 : free / 2, h = (y1 - y0) * Z; // how much closer to the headline it may grow; the rest grows downwards
    const k = clamp(Math.min(room.w / (x1 - x0) / Z, (ih * Z + (c.clear ? 0 : free / 2 + near)) / h, most / Z), 1, 1.32);
    return { x: (iw / 2 - ((x0 + x1) / 2) * k) * Z, y: (ih / 2 - ((y0 + y1) / 2) * k) * Z + Math.max(0, (h * k - ih * Z) / 2 - near), s: k };
  };
  const turns = [...new Set(life.flatMap((x) => [x.a, x.z, ...(x.q.less || []).map((m) => m.t)]).filter((x) => x < out - 0.4))].sort((a, b) => a - b);
  const start = middle((turns[0] ?? 0) + 0.7);
  if (start) Object.assign(pan.base, start);
  turns.forEach((t, i) => {
    const m = middle(t);
    if (!m || t < (turns[0] ?? 0) + 0.7 || (turns[i + 1] && turns[i + 1] - t < 0.3)) return;
    const comes = life.some((x) => x.a === t); // room is made before something comes, and after something has gone
    pan.to(m, comes ? t - 0.5 : t - 0.1, comes ? 0.7 : 0.9, "io");
  });
  // ---- the camera goes close to one thing for a moment, and back
  const eye = mover(el("div"), { k: 0 }), aim = { x: 0, y: 0 };
  looks.slice(0, 2).forEach((l, i, L) => {
    const till = Math.min(l.t + 2.1, (L[i + 1]?.t ?? 99) - 0.75, out - 1.0);
    if (till - l.t > 0.8) eye.to({ k: 1 }, l.t, 0.75, "io").to({ k: 0 }, till, 0.75, "io"), (l.till = till + 0.75);
  });
  const CLOSE = 1.55;
  const swappers = Object.values(nodes).filter((q) => q.swaps);

  // ---- for the checks: what a person would object to
  const busy = [...heads, ...Object.values(nodes)].flatMap((q) => Object.values(q.tw).flat().map((m) => m.t)).concat(Object.values(nodes).flatMap((q) => [...(q.fills || []), ...(q.fills || []).map((f) => ({ t: f.t + (f.d || 0) })), ...(q.swaps || [])].map((f) => f.t))).filter((t) => t > 0 && t < out).sort((a, b) => a - b);
  window.look = (t) => {
    const bad = [];
    if (t < 1) {
      let p = 0.1;
      for (const b of [...busy, out]) (b - p > (c.clear ? 3.3 : 2.6) && bad.push(`nothing happens between ${p.toFixed(1)}s and ${b.toFixed(1)}s`)), (p = Math.max(p, b));
      if (blocks.length && Z < (c.clear ? 0.68 : 0.95)) bad.push("too much on screen: everything had to be made small. Use fewer blocks or parts");
    }
    const W = innerWidth, H = innerHeight, head = title ? T.getBoundingClientRect() : null;
    if (t > dur * 0.5 && t < out && blocks.length && !(eye.v?.k > 0.03)) {
      const L = life.filter((x) => x.a <= t && x.z > t).map((x) => x.q.e.getBoundingClientRect());
      if (L.length && !c.clear) {
        const w = Math.max(...L.map((r) => r.right)) - Math.min(...L.map((r) => r.left)), h = Math.max(...L.map((r) => r.bottom)) - Math.min(...L.map((r) => r.top));
        if ((w * h) / (room.w * room.h) < (tall ? 0.26 : 0.36)) bad.push("the picture is mostly empty: use larger blocks with more in them, another layout, or one huge thing");
      }
    }
    for (const id in nodes) {
      if (eye.v?.k > 0.03) break; // on purpose partly outside
      const q = nodes[id];
      if (!q.v || q.v.o < 0.5 || q.e.classList.contains("st-loose") || q.of?.e.classList.contains("st-loose")) continue;
      if (life.some((x) => x.q === q && x.z <= t)) continue; // an unboxed group whose contents have all left
      for (const e of [q.text, q.num, q.name]) if (e && e.scrollWidth > e.clientWidth + 3 && getComputedStyle(e).display !== "inline") bad.push(`the text "${e.textContent.slice(0, 30)}" in ${id} is too long for its place`);
      if (Math.abs(q.v.r % 180) > 1) continue; // while it turns, the corners of its invisible box stick out, not what is seen
      const r = q.e.getBoundingClientRect();
      if (q.v.x === 0 && q.v.s <= 1.001 && (r.left < 0 || r.top < 0 || r.right > W || r.bottom > H)) bad.push(`${id} leaves the picture`);
      if (head && q.kind === "block" && q.v.y < 1 && r.top < head.bottom - 6 && r.bottom > head.top && r.left < head.right && r.right > head.left) bad.push(`${id} covers the title`);
    }
    return bad;
  };

  return (t) => {
    const leave = at(t, out, 0.5, ease.in);
    world.style.opacity = (1 - leave).toFixed(3);
    if (glass) {
      const k = spring(t, 0.02, { dur: 0.8, bounce: 0.12 });
      css(glass, { opacity: clamp(t / 0.25).toFixed(3), transform: `translateY(${((1 - k) * 60).toFixed(1)}px) scale(${lerp(0.94, 1, k).toFixed(4)})` });
    }
    for (const q of A) q.draw(t);
    if (depth) depth(t);
    if (giant) css(giant, { opacity: (at(t, 0.1, 1.1, ease.soft) * (1 - 0.7 * eye.v.k)).toFixed(3), transform: `translateX(${lerp(70, -50, clamp(t / dur)).toFixed(1)}px) scale(${lerp(1.06, 1, at(t, 0.1, 1.6)).toFixed(4)})` });
    let { x: px, y: py, s: ps } = pan.v;
    const k = eye.v.k, l = looks.find((q) => t >= q.t - 0.01 && t <= (q.till ?? -1));
    if (k > 0.001 && l) {
      const E = lerp(1, CLOSE, k), mx = box.x + box.w / 2 - parseFloat(stage.style.left), my = box.y + box.h / 2 - parseFloat(stage.style.top);
      const qx = px + ps * Z * l.q.at0.cx, qy = py + ps * Z * l.q.at0.cy;
      px = mx + E * (px - mx) - k * E * (qx - mx);
      py = my + E * (py - my) - k * E * (qy - my);
      ps *= E;
    }
    if (looks.length) {
      if (k > 0.03) stage.dataset.loose = 1;
      else delete stage.dataset.loose;
      if (title) T.style.opacity = (1 - clamp(k * 1.6)).toFixed(3);
    }
    stage.style.translate = `${px.toFixed(2)}px ${py.toFixed(2)}px`;
    stage.style.scale = ps.toFixed(4);
    for (const q of swappers) {
      if (q.S && t >= q.swaps[0].t + 0.16) q.S.forEach((s) => (s.style.opacity = 1));
      swap(q, t);
    }
    for (const w of wires) {
      const k = at(t, w.t, 0.7, ease.io), o = Math.min(w.a.v.o * (1 - 0.6 * w.a.v.dim), w.b.v.o * (1 - 0.6 * w.b.v.dim));
      w.path.setAttribute("stroke-dasharray", `${k.toFixed(4)} 2`);
      w.path.parentNode.style.opacity = clamp(o).toFixed(3);
      w.path.style.visibility = k < 0.01 ? "hidden" : "";
      w.ends[0].style.opacity = k > 0.02 ? 1 : 0;
      w.ends[1].style.opacity = k > 0.97 ? 1 : 0;
      w.dots.forEach((d, i) => {
        const x = (t * 0.42 + i / 3) % 1, z = w.path.getPointAtLength(w.long * x);
        d.setAttribute("cx", z.x), d.setAttribute("cy", z.y);
        d.style.opacity = k > 0.99 ? Math.sin(x * Math.PI).toFixed(2) : 0;
      });
    }
  };
};
