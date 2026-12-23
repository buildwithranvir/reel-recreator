// Acts out a script the AI wrote. It invents the objects (built from shapes), who stands where, and what happens on which word.
// This file knows no scenes. It only knows how to balance a picture and how things fall, land, push, break and fill.
// plan: {things: [{id, parts, aspect, size, many, arrange, how, of, label, enters, word}], events: [{word, who, which, act, to}], words?: {text, word}}
const SIZE = { tiny: 90, small: 150, medium: 260, large: 420, huge: 600 };

/** An object fills its own box: shapes drawn small in one corner are stretched out to all of it, the same both ways. */
function whole(q) {
  const P = (q.parts || []).slice(0, 10);
  if (!P.length) return;
  for (const p of P) (p.w = Math.max(3, p.w)), (p.h = Math.max(3, p.h));
  const x0 = Math.min(...P.map((p) => p.x - p.w / 2)), x1 = Math.max(...P.map((p) => p.x + p.w / 2)), y0 = Math.min(...P.map((p) => p.y - p.h / 2)), y1 = Math.max(...P.map((p) => p.y + p.h / 2));
  const kx = 100 / (x1 - x0), ky = 100 / (y1 - y0);
  q.aspect = Math.min(4, Math.max(0.25, ((+q.aspect || 1) * (x1 - x0)) / (y1 - y0)));
  q.parts = P.map((p) => ({ ...p, x: (p.x - x0) * kx, y: (p.y - y0) * ky, w: p.w * kx, h: p.h * ky }));
}
export default (s, plan) => {
  const { W, H } = s, tall = H > W;
  const things = plan.things.slice(0, 6), by = {};
  for (const q of things) (by[q.id] = q), whole(q);
  // ---- how big, in free units
  for (const q of things) {
    const a = Math.min(4, Math.max(0.25, +q.aspect || 1)), m = SIZE[q.size] || 260;
    q.w = a >= 1 ? m * Math.min(a, 2.6) : m;
    q.h = a >= 1 ? q.w / a : m / a;
    if (a < 1 && q.h > 640) (q.w *= 640 / q.h), (q.h = 640);
    q.n = Math.max(1, Math.min(24, Math.round(q.many) || 1));
  }
  /** spots for a crowd, around 0,0 */
  const crowd = (q, room) => {
    const { n } = q, L = [];
    let { w, h } = q, how = n === 1 ? "one" : q.arrange;
    const g = 0.14 * Math.min(w, h);
    if (how === "row") for (let i = 0; i < n; i++) L.push([(i - (n - 1) / 2) * (w + g), 0, 0]);
    else if (how === "stack") for (let i = 0; i < n; i++) L.push([(s.random(i) - 0.5) * w * 0.06, (n - 1 - i) * h * 1.04 - ((n - 1) * h * 1.04) / 2, (s.random(i + 9) - 0.5) * 3]);
    else if (how === "pile") {
      let left = n, base = Math.ceil((Math.sqrt(8 * n + 1) - 1) / 2), y = 0, i = 0;
      while (left > 0) {
        const k = Math.min(base, left);
        for (let j = 0; j < k; j++, i++) L.push([(j - (k - 1) / 2) * w * 1.03 + (s.random(i) - 0.5) * w * 0.1, y, (s.random(i + 5) - 0.5) * 12]);
        left -= k;
        base = Math.max(1, base - 1);
        y -= h * 0.98;
      }
      const mid = y / 2 + h / 2;
      L.forEach((p) => (p[1] -= mid - h * 0.5 + h * 0.5));
    } else if (how === "ring") {
      const r = Math.max(w * 1.2, (n * Math.hypot(w, h) * 0.95) / (2 * Math.PI));
      for (let i = 0; i < n; i++) L.push([Math.cos((i / n) * 6.283 - 1.571) * r, Math.sin((i / n) * 6.283 - 1.571) * r, 0]);
    } else if (n > 1) {
      const cols = Math.max(1, Math.round(Math.sqrt((n * h * 1.6) / w))), loose = how === "scatter" ? 1 : 0;
      for (let i = 0; i < n; i++) L.push([((i % cols) - (Math.min(cols, n) - 1) / 2) * (w + g * (1 + loose)) + loose * (s.random(i) - 0.5) * w * 0.5, (Math.floor(i / cols) - (Math.ceil(n / cols) - 1) / 2) * (h + g * (1 + loose)) + loose * (s.random(i + 7) - 0.5) * h * 0.5, loose * (s.random(i + 3) - 0.5) * 34]);
    } else L.push([0, 0, 0]);
    const bw = Math.max(...L.map((p) => p[0])) - Math.min(...L.map((p) => p[0])) + w, bh = Math.max(...L.map((p) => p[1])) - Math.min(...L.map((p) => p[1])) + h;
    const k = room ? Math.min(1, room[0] / bw, room[1] / bh) : 1;
    return { L: L.map(([x, y, r]) => [x * k, y * k, r]), k, bw: bw * k, bh: bh * k };
  };
  // ---- who stands where: first those that stand on their own, then those that stand by them
  const done = new Set(), lone = things.filter((q) => !by[q.of] || q.of === q.id || q.how === "alone");
  const put = (q, x, y, room) => {
    const c = crowd(q, room);
    Object.assign(q, { cx: x, cy: y, k: c.k, bw: c.bw, bh: c.bh, spots: c.L });
    done.add(q.id);
  };
  let along = 0;
  lone.forEach((q, i) => {
    const c = crowd(q), d = tall ? c.bh : c.bw;
    along += i ? 130 : 0;
    put(q, tall ? 0 : along + d / 2, tall ? along + d / 2 : 0);
    along += d;
  });
  if (!tall && lone.length > 1) lone.forEach((q) => (q.cy = -q.bh / 2)); // they stand on one ground
  for (let r = 0; r < 6; r++)
    for (const q of things) {
      if (done.has(q.id) || (!done.has(q.of) && r < 5)) continue;
      const o = by[q.of] || lone[0], c = crowd(q), g = 0.12 * Math.min(q.w, q.h) + 26;
      if (!done.has(o?.id)) put(q, 0, 0);
      else if (q.how === "in") {
        const f = crowd(q, [o.bw * 0.8, o.bh * 0.74]);
        put(q, o.cx, o.cy + (q.n > 1 && ["pile", "row", "stack"].includes(q.arrange) ? o.bh * 0.42 - f.bh / 2 : 0), [o.bw * 0.8, o.bh * 0.74]);
      } else if (q.how === "on") {
        const f = crowd(q, [o.bw * 0.92, 620]);
        put(q, o.cx, o.cy - o.bh / 2 - f.bh / 2, [o.bw * 0.92, 620]);
      } else if (q.how === "above") put(q, o.cx, o.cy - o.bh / 2 - c.bh / 2 - g * 1.6);
      else if (q.how === "below") put(q, o.cx, o.cy + o.bh / 2 + c.bh / 2 + g * 1.6);
      else if (q.how === "left") put(q, o.cx - o.bw / 2 - c.bw / 2 - g * 2, o.cy + o.bh / 2 - c.bh / 2);
      else put(q, o.cx + o.bw / 2 + c.bw / 2 + g * 2, o.cy + o.bh / 2 - c.bh / 2);
      // two things never stand in the same place
      for (let n = 0; n < 8; n++) {
        const hit = q.how !== "in" && things.find((p) => p !== q && p !== o && done.has(p.id) && Math.abs(p.cx - q.cx) < (p.bw + q.bw) / 2 && Math.abs(p.cy - q.cy) < (p.bh + q.bh) / 2 - 2 && p.how !== "in");
        if (!hit) break;
        if (q.how === "above" || q.how === "on") q.cy = hit.cy - (hit.bh + q.bh) / 2 - 20;
        else if (q.how === "below") q.cy = hit.cy + (hit.bh + q.bh) / 2 + 20;
        else q.cx = hit.cx + (q.how === "left" ? -1 : 1) * ((hit.bw + q.bw) / 2 + 30);
      }
    }
  // ---- the whole picture fills the paper
  const say = String(plan.words?.text || "").trim(), band = say ? (tall ? 300 : 170) : 0, top = tall ? 210 : 70, foot = (tall ? 340 : 70) + (things.some((q) => q.label) ? 50 : 0);
  const x0 = Math.min(...things.map((q) => q.cx - q.bw / 2)), x1 = Math.max(...things.map((q) => q.cx + q.bw / 2)), y0 = Math.min(...things.map((q) => q.cy - q.bh / 2)), y1 = Math.max(...things.map((q) => q.cy + q.bh / 2));
  const Z = Math.min((W - 200) / (x1 - x0), (H - top - foot - band) / (y1 - y0), 2.6), ox = W / 2 - ((x0 + x1) / 2) * Z, oy = top + band + (H - top - foot - band) / 2 - ((y0 + y1) / 2) * Z;
  const ground = oy + y1 * Z;

  // ---- building every object from the shapes the AI gave it
  const body = (g, q, w, h) => {
    const P = (q.parts || []).slice(0, 10);
    for (const p of P.length ? P : [{ shape: "rect", x: 50, y: 50, w: 100, h: 100, color: "card" }]) {
      const o = { x: ((p.x - 50) / 100) * w, y: ((p.y - 50) / 100) * h, color: p.color || "card", shadow: p === P[0] && w > 60 };
      const pw = (Math.max(2, p.w) / 100) * w, ph = (Math.max(2, p.h) / 100) * h;
      if (p.color === "card" && p === P[0]) o.outline = "line";
      if (p.shape === "circle") pw / ph > 1.25 || ph / pw > 1.25 ? g.rect({ ...o, w: pw, h: ph, r: Math.min(pw, ph) / 2 }) : g.circle({ ...o, r: Math.min(pw, ph) / 2 });
      else if (p.shape === "triangle") g.path({ ...o, fill: true, d: `M0 ${-ph / 2}L${pw / 2} ${ph / 2}L${-pw / 2} ${ph / 2}Z` });
      else if (p.shape === "bowl") g.path({ ...o, fill: true, d: `M${-pw / 2} ${-ph / 2}H${pw / 2}Q${pw / 2} ${ph / 2} 0 ${ph / 2}Q${-pw / 2} ${ph / 2} ${-pw / 2} ${-ph / 2}Z` });
      else if (p.shape === "ring") g.circle({ ...o, outline: undefined, r: Math.min(pw, ph) / 2 - 4, stroke: Math.max(6, Math.min(pw, ph) * 0.1) });
      else g.rect({ ...o, w: pw, h: ph, r: Math.min(pw, ph) * (p.round ? 0.5 : 0.14) });
    }
  };
  /** colour for writing in the middle of an object, or null when its shapes would run through the writing (w,h: how much room it needs, in percent) */
  const on = (q, w, h) => {
    const P = q.parts?.length ? q.parts : [{ shape: "rect", x: 50, y: 50, w: 100, h: 100, color: "card" }];
    let under = null;
    for (const p of P) {
      const dx = Math.abs(p.x - 50), dy = Math.abs(p.y - 50), k = p.shape === "rect" ? 1 : p.shape === "ring" ? 0.76 : 0.8;
      if (dx >= (p.w + w) / 2 || dy >= (p.h + h) / 2) continue; // nowhere near it
      const holds = p.shape !== "triangle" && dx + w / 2 <= (p.w * k) / 2 && dy + h / 2 <= (p.h * k) / 2;
      if (!holds) return null;
      if (p.shape !== "ring") under = p.color || "card"; // inside a ring one sees what is behind it
    }
    return under && (["ink", "accent", "good", "bad", "soft"].includes(under) ? "onaccent" : "ink");
  };
  const order = [...things.filter((q) => q.how !== "in"), ...things.filter((q) => q.how === "in")];
  for (const q of order) {
    const w = q.w * q.k * Z, h = q.h * q.k * Z;
    q.sw = w;
    q.sh = h;
    q.home = { x: ox + q.cx * Z, y: oy + q.cy * Z, w: q.bw * Z, h: q.bh * Z };
    q.all = q.spots.map(([x, y, r], i) => {
      const at = { x: q.home.x + x * Z, y: q.home.y + y * Z, rotate: r };
      const g = s.group(at), it = { g, q, i, x: at.x, y: at.y, r, k: 1, gone: false, w, h };
      it.in = g.group({}); // shakes and squashes, without disturbing the way it travels
      body(it.in, q, w, h);
      const iz = Math.min(w, h) * 0.5, ic = q.icon && q.icon !== "none" ? on(q, (iz / w) * 100, (iz / h) * 100) : null;
      if (ic) it.in.icon(q.icon, { size: iz, color: ic });
      if (q.label && (q.n === 1 || w > 110)) {
        const size = Math.min(h * 0.42, (w * 1.45) / Math.max(4, q.label.length), 120);
        const lc = ic ? null : on(q, ((size * 0.58 * q.label.length) / w) * 100, ((size * 1.05) / h) * 100);
        if (size >= 30 && lc) it.in.text(q.label, { size, color: lc, bold: true });
        else if (q.n === 1) {
          const stands = q.how === "on" || q.how === "above" || things.some((o) => o.of === q.id && o.how === "below"); // something is under it: the name goes beside it
          it.in.text(q.label, stands ? { x: w / 2 + 24, size: 48, bold: true, align: "left" } : { y: h / 2 + 44, size: 48, bold: true });
        }
      }
      return it;
    });
  }
  // ---- coming in
  const late = Math.max(1, s.dur - 1.6);
  let last = 0;
  const main = [...things].sort((a, b) => b.bw * b.bh - a.bw * a.bh)[0]; // the picture never starts empty
  order.forEach((q, j) => {
    const heard = q.word && q !== main ? s.say(q.word) : 0, t0 = Math.min(late, Math.max(j ? 0.15 * j : 0, heard > 0.2 ? heard - 0.1 : 0)), step = Math.min(0.09, 0.9 / q.n);
    q.t0 = t0;
    q.all.forEach((it) => {
      const at = t0 + it.i * step, e = q.enters, far = { left: { x: -W * 0.3 }, right: { x: W * 1.3 }, top: { y: -H * 0.35 }, bottom: { y: H * 1.35 } }[e];
      if (far) it.g.from({ ...far, rotate: it.r + (s.random(it.i) - 0.5) * 30 }, { at, dur: e === "top" ? 0.6 : 0.8, ease: e === "top" ? "in" : "out" });
      else it.g.from({ scale: 0, opacity: 0 }, { at, dur: 0.75, ease: "spring" });
      if (e === "top") squash(it, at + 0.6);
      it.free = at + 0.8;
      last = Math.max(last, it.free);
    });
  });
  function squash(it, at, k = 1) {
    it.in.to({ scaleY: 1 - 0.13 * k, scaleX: 1 + 0.09 * k, y: it.h * 0.06 * k }, { at, dur: 0.07, ease: "out" }).to({ scaleY: 1, scaleX: 1, y: 0 }, { at: at + 0.07, dur: 0.55, ease: "bounce" });
  }
  const shake = (it, at, k = 1, d = 0.6) => {
    for (let n = 0; n < d / 0.07; n++) it.in.to({ x: (n % 2 ? -1 : 1) * 13 * k * (1 - n / (d / 0.07)), rotate: (n % 2 ? 1 : -1) * 2.4 * k * (1 - n / (d / 0.07)) }, { at: at + n * 0.07, dur: 0.07, ease: "inout" });
    it.in.to({ x: 0, rotate: 0 }, { at: at + d, dur: 0.1 });
  };
  const go = (it, x, y, at, d = 0.7, e = "inout", more = {}) => {
    it.g.to({ x, y, ...more }, { at, dur: d, ease: e });
    Object.assign(it, { x, y });
    if (more.rotate !== undefined) it.r = more.rotate;
    if (more.scale !== undefined) it.k = more.scale;
  };
  /** thrown: sideways at one speed, down faster and faster */
  const fall = (it, side, at, floor = H * 1.4, d = 0.95) => {
    const x = it.x + side * (it.w * 0.75 + 90);
    it.g.to({ x: it.x + side * it.w * 0.6 }, { at, dur: 0.3, ease: "in" }).to({ x: x + side * 60 }, { at: at + 0.3, dur: d, ease: "line" }).to({ y: floor }, { at: at + 0.22, dur: d, ease: "in" }).to({ rotate: it.r + side * 115 }, { at: at + 0.1, dur: d + 0.1, ease: "in" });
    Object.assign(it, { x: x + side * 60, y: floor, gone: floor > H });
  };
  // ---- what happens
  let prev = 0;
  const E = plan.events.slice(0, 9);
  E.forEach((v, n) => {
    const q = by[v.who];
    if (!q) return;
    const o = by[v.to], here = q.all.filter((i) => !i.gone);
    const heard = v.word ? s.say(v.word) : 0;
    let t = Math.max(q.t0 + 0.75, heard > 0.2 ? heard : prev + 0.55);
    t = Math.min(t, s.dur - 1.7 + n * 0.05);
    prev = t;
    const L = v.which === "first" ? here.slice(0, 1) : v.which === "last" ? here.slice(-1) : v.which === "half" ? here.slice(0, Math.ceil(here.length / 2)) : v.which === "all_but_one" ? here.slice(1) : here;
    const gap = Math.min(v.which === "one_by_one" ? 0.32 : 0.05, Math.max(0.02, (s.dur - 1.3 - t) / Math.max(1, L.length)));
    const T = (i) => Math.max(t + i * gap, Math.min(L[i].free ?? 0, t + 0.6));
    const spot = o?.home, sided = o ? Math.sign(spot.x - q.home.x) || 1 : 1;
    L.forEach((it, i) => {
      const at = T(i);
      switch (v.act) {
        case "fall_off": return fall(it, it.x < (o?.home.x ?? q.home.x) - 1 ? -1 : 1, at);
        case "drop_onto": if (o) {
          const y = spot.y - spot.h / 2 - it.h / 2, x = spot.x + (L.length > 1 ? (i / (L.length - 1) - 0.5) * Math.max(0, spot.w - it.w) * 0.8 : 0);
          go(it, x, it.y, at, 0.35, "inout");
          go(it, x, y, at + 0.3, 0.45, "in", { rotate: 0 });
          squash(it, at + 0.75);
          return o.all.forEach((p) => !p.gone && squash(p, at + 0.76, 0.6));
        } return squash(it, at);
        case "go_into": if (o) {
          go(it, spot.x + (s.random(i) - 0.5) * spot.w * 0.2, spot.y, at, 0.6, "inout", { scale: 0.05 });
          it.g.to({ opacity: 0 }, { at: at + 0.5, dur: 0.1 });
          it.gone = true;
          return o.all.forEach((p) => !p.gone && p.in.to({ scale: 1.07 }, { at: at + 0.55, dur: 0.1 }).to({ scale: 1 }, { at: at + 0.65, dur: 0.45, ease: "bounce" }));
        } return;
        case "go_to": if (o) go(it, spot.x - sided * (spot.w / 2 + it.w * 0.62 + (L.length - 1 - i) * it.w * 0.5), it.y, at, 0.8, "inout"); return;
        case "hit": if (o) {
          const x = it.x, y = it.y, tx = spot.x - sided * (spot.w / 2 + it.w / 2 - 6);
          it.g.to({ x: x - sided * 50 }, { at, dur: 0.22, ease: "out" }).to({ x: tx, y: Math.max(spot.y - spot.h / 2, Math.min(spot.y + spot.h / 2, y)) }, { at: at + 0.22, dur: 0.24, ease: "in" }).to({ x, y }, { at: at + 0.46, dur: 0.6, ease: "out" });
          return o.all.forEach((p) => !p.gone && shake(p, at + 0.46, 1, 0.45));
        } return;
        case "break_apart": {
          it.g.to({ opacity: 0 }, { at: at + 0.28, dur: 0.05 });
          shake(it, at, 0.8, 0.28);
          for (let k = 0; k < Math.max(3, Math.round(12 / L.length)); k++) {
            const a = s.random(k + i * 13) * 6.283, d = 0.3 + s.random(k + 40) * 0.3, z = Math.min(it.w, it.h) * (0.12 + s.random(k + 8) * 0.16), f = s.group({ x: it.x, y: it.y, opacity: 0 });
            f.path({ fill: true, color: q.parts?.[0]?.color || "card", outline: "line", d: `M${-z} ${-z * 0.6}L${z * 0.8} ${-z}L${z} ${z * 0.7}L${-z * 0.5} ${z}Z` });
            const fx = it.x + Math.cos(a) * it.w * (0.5 + d), fy = Math.min(ground, it.y + it.h * 0.5) - z * 0.5;
            f.to({ opacity: 1 }, { at: at + 0.28, dur: 0.01 }).to({ x: fx }, { at: at + 0.28, dur: 0.7, ease: "soft" }).to({ y: it.y - Math.abs(Math.sin(a)) * it.h * 0.5, rotate: a * 40 }, { at: at + 0.28, dur: 0.22, ease: "out" }).to({ y: fy, rotate: a * 90 }, { at: at + 0.5, dur: 0.45, ease: "in" });
          }
          it.gone = true;
          return;
        }
        case "fill_up": case "drain": {
          // what fills it stays inside its biggest shape, behind everything drawn on top of that
          const P = q.parts || [], b = P.reduce((m, p) => (!m || p.w * p.h > m.w * m.h ? p : m), null) || { x: 50, y: 50, w: 100, h: 100 }, up = v.act === "fill_up";
          const bw = (b.w / 100) * it.w, bh = (b.h / 100) * it.h, bx = ((b.x - 50) / 100) * it.w, by = ((b.y - 50) / 100) * it.h, full = bh * 0.86, low = by + full / 2;
          const round = b.shape === "bowl" || b.shape === "circle", lid = it.in.rect({ shadow: false, x: bx, y: up ? low : by, w: bw * (round ? 0.6 : 0.88), h: up ? 0 : full * (round ? 0.8 : 1), r: Math.min(bw, bh) * (round ? 0.2 : 0.06), color: b.color === "accent" ? "good" : "accent", opacity: up ? 1 : 0 });
          const behind = it.in.g.children[P.indexOf(b) + 1];
          if (behind && behind !== lid.g) it.in.g.insertBefore(lid.g, behind);
          if (!up) lid.to({ opacity: 1 }, { at: at - 0.25, dur: 0.2 });
          lid.to({ h: up ? full * (round ? 0.8 : 1) : 0, y: up ? by + (round ? full * 0.1 : 0) : low }, { at, dur: 1.1, ease: "inout" });
          return;
        }
        case "multiply": {
          for (let k = 1; k <= Math.min(6, Math.floor(24 / L.length)); k++) {
            const side = k % 2 ? 1 : -1, far = Math.ceil(k / 2) * it.w * 0.72, g = s.group({ x: it.x, y: it.y, opacity: 0 });
            body(g, q, it.w, it.h);
            const x = Math.max(it.w * 0.4, Math.min(W - it.w * 0.4, it.x + side * far));
            g.to({ opacity: 1 }, { at: at + k * 0.09, dur: 0.05 }).to({ x, y: it.y + (s.random(k) - 0.5) * it.h * 0.3, rotate: side * k * 2 }, { at: at + k * 0.09, dur: 0.7, ease: "spring" });
            q.all.push({ g, in: g, q, i: q.all.length, x, y: it.y, r: 0, k: 1, w: it.w, h: it.h, free: at + 0.8 });
          }
          return;
        }
        case "line_up": { const w = Math.min(it.w * 1.12, (W - 200) / L.length); return go(it, W / 2 + (i - (L.length - 1) / 2) * w, q.home.y, at, 0.8, "spring", { rotate: 0 }); }
        case "scatter": return go(it, Math.max(130, Math.min(W - 130, it.x + (s.random(i + 2) - 0.5) * W * 0.55)), Math.max(top + band + 60, Math.min(H - foot - 40, it.y + (s.random(i + 31) - 0.5) * H * 0.5)), at, 0.7, "out", { rotate: (s.random(i + 77) - 0.5) * 120 });
        case "grow": { const z = Math.max(it.k, Math.min(it.k * 1.45, (H - top - band - foot) / it.h, (W - 120) / it.w)); return go(it, it.x, Math.max(it.y, top + band + (z * it.h) / 2), at, 0.8, "spring", { scale: z }); } // never over the words
        case "shrink": return go(it, it.x, it.y + it.h * it.k * 0.25, at, 0.7, "inout", { scale: it.k * 0.5 });
        case "tilt": return go(it, it.x, it.y, at, 0.8, "bounce", { rotate: it.r + 14 });
        case "spin": return go(it, it.x, it.y, at, 1.1, "inout", { rotate: it.r + 360 });
        case "jump": it.g.to({ y: it.y - it.h * 0.45 }, { at, dur: 0.28, ease: "soft" }).to({ y: it.y }, { at: at + 0.28, dur: 0.26, ease: "in" }); return squash(it, at + 0.54);
        case "shake": return shake(it, at, 1.2, 0.8);
        case "rise": return go(it, it.x, Math.max(top + band + it.h / 2, it.y - H * 0.25), at, 0.9, "inout");
        case "vanish": it.g.to({ opacity: 0, scale: it.k * 0.6 }, { at, dur: 0.4, ease: "in" }); it.gone = true; return;
        case "turn_bad": case "turn_good": {
          const c = v.act === "turn_bad" ? "bad" : "good", z = Math.min(it.w, it.h), m = it.in.group({ x: it.w * 0.42, y: -it.h * 0.42, scale: 0 }), r = Math.max(26, Math.min(64, z * 0.24));
          m.circle({ r, color: c });
          m.path({ color: "onaccent", stroke: r * 0.2, d: c === "bad" ? `M${-r * 0.35} ${-r * 0.35}L${r * 0.35} ${r * 0.35}M${r * 0.35} ${-r * 0.35}L${-r * 0.35} ${r * 0.35}` : `M${-r * 0.42} 0L${-r * 0.1} ${r * 0.34}L${r * 0.45} ${-r * 0.32}` });
          m.to({ scale: 1 }, { at, dur: 0.6, ease: "bounce" });
          return c === "bad" ? shake(it, at, 0.7, 0.4) : squash(it, at, -0.6);
        }
      }
    });
  });
  if (say) {
    const size = Math.min(tall ? 104 : 96, ((W - 180) * (tall ? 3.2 : 1.75)) / Math.max(8, say.length)), at = Math.max(0.3, Math.min(s.dur - 2, plan.words.word ? s.say(plan.words.word) : 0.3));
    s.text(say, { x: W / 2, y: top + band / 2 - 10, size, bold: true, width: tall ? W - 160 : undefined }).from({ y: top + band / 2 + 40, opacity: 0 }, { at, dur: 0.6 });
  }
};
