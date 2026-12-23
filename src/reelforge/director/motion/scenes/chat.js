// Asking an AI something. props: {who?: "ChatGPT", logo?, ask, answer, cues?: [ask, send, answer]}
import { icon, known } from "./parts.js";
export default ({ who = "AI", logo, ask, answer = "", cues }, c) => {
  const { box, world, el, svg, at, ease, put, spring, typed, tall, out, dur, lerp, rnd, clamp, w, h } = c;
  const W = Math.min(box.w, tall ? 944 : 1500), x = box.x + (box.w - W) / 2;
  let H = box.h, y = box.y;
  const win = el("div", "abs card", world);
  Object.assign(win.style, { left: x + "px", top: y + "px", width: W + "px", height: H + "px", overflow: "hidden", borderRadius: "34px" });
  const fs = tall ? 50 : 56, pad = tall ? 44 : 56;
  const bar = el("div", "", win);
  Object.assign(bar.style, { position: "absolute", left: 0, right: 0, top: 0, height: "96px", display: "flex", alignItems: "center", gap: "18px", padding: `0 ${pad}px`, borderBottom: "1px solid var(--line)", background: "var(--card)", zIndex: 2 });
  const badge = (parent, d) => {
    const b = el("div", "", parent);
    Object.assign(b.style, { width: d + "px", height: d + "px", flex: "none", borderRadius: "30%", background: "var(--ink)", color: "var(--card)", display: "grid", placeItems: "center" });
    icon(known(logo || who) ? logo || who : who, d * 0.6, b, { plain: true, color: "var(--card)" });
    return b;
  };
  badge(bar, 52);
  Object.assign(el("div", "text", bar, who).style, { fontSize: "34px", fontWeight: 600 });
  const inH = 132, body = el("div", "", win);
  Object.assign(body.style, { position: "absolute", left: pad + "px", right: pad + "px", top: "96px", bottom: inH + 28 + "px" });
  const input = el("div", "", win);
  Object.assign(input.style, { position: "absolute", left: pad + "px", right: pad + "px", bottom: "36px", height: inH - 28 + "px", borderRadius: "30px", background: "var(--card2)", border: "1px solid var(--line)", display: "flex", alignItems: "center", padding: "0 18px 0 34px", gap: "16px", overflow: "hidden" });
  const line = el("div", "text", input);
  Object.assign(line.style, { flex: 1, minWidth: 0, fontSize: fs * 0.92 + "px", whiteSpace: "nowrap", overflow: "hidden", display: "flex", justifyContent: "flex-start" });
  line.dataset.loose = 1;
  const inner = el("span", "", line);
  const send = el("div", "tap", input);
  Object.assign(send.style, { width: "72px", height: "72px", flex: "none", borderRadius: "24px", display: "grid", placeItems: "center" });
  const ar = svg("svg", { width: 38, height: 38, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": 2.6, "stroke-linecap": "round", "stroke-linejoin": "round" }, send);
  svg("path", { d: "M12 19V5M5.5 11.5L12 5l6.5 6.5" }, ar);
  // the sent message, and the answer under it
  const mine = el("div", "text", body, ask);
  Object.assign(mine.style, { position: "absolute", right: 0, top: "40px", maxWidth: "80%", background: "var(--accent)", color: "var(--on-accent)", padding: "24px 32px", borderRadius: "30px 30px 10px 30px", fontSize: fs + "px", transformOrigin: "100% 100%" });
  mine.dataset.loose = 1; // a long talk scrolls it out at the top, as in a real chat
  const mh = mine.offsetHeight, reply = el("div", "", body);
  Object.assign(reply.style, { position: "absolute", left: 0, right: 0, top: 40 + mh + 40 + "px", display: "flex", gap: "24px" });
  const b2 = badge(reply, 60);
  const txt = el("div", "text", reply);
  Object.assign(txt.style, { flex: 1, fontSize: fs + "px", lineHeight: 1.36, paddingTop: "4px" });
  const words = answer.split(/\s+/).filter(Boolean).map((q) => {
    const s = el("span", "", txt, q);
    txt.append(" ");
    return s;
  });
  const dots = el("div", "abs", reply);
  Object.assign(dots.style, { left: "84px", top: "22px", display: "flex", gap: "11px" });
  const D = [0, 1, 2].map(() => Object.assign(el("div", "", dots), {}));
  D.forEach((d) => Object.assign(d.style, { width: "15px", height: "15px", borderRadius: "50%", background: "var(--soft)" }));
  const talk = 40 + mh + 40 + Math.max(90, reply.offsetHeight) + 40;
  H = Math.min(box.h, 96 + talk + inH + 28);
  y = box.y + (box.h - H) / 2;
  win.style.height = H + "px";
  win.style.top = y + "px";
  const need = talk - (H - 96 - inH - 28);
  const [t0, t1, t2] = cues?.length >= 3 ? cues : [0.55, 0, 0];
  const cps = clamp(ask.length / Math.max(0.8, dur * 0.26), 22, 60);
  let full = t0;
  while (typed(ask, full, t0, cps) < ask.length && full < dur) full += 0.05;
  const ts = Math.max(t1 || 0, full + 0.12), ta = Math.max(t2 || 0, ts + 0.75);
  const per = clamp((out - 0.7 - ta) / Math.max(1, words.length), 0.02, 0.11);
  const wt = words.map((_, k) => ta + k * per + (rnd(k * 3.1) - 0.5) * per * 0.9);
  return (t) => {
    const a = spring(t, 0, { dur: 0.95, bounce: 0.12 }), b = at(t, out, 0.45, ease.in);
    put(win, { y: (1 - a) * 150 + b * 90, s: 0.95 + a * 0.05 - b * 0.03, o: at(t, 0, 0.3) * (1 - b), rx: (1 - a) * 7 });
    const n = t < ts ? typed(ask, t, t0, cps) : 0;
    inner.textContent = n ? ask.slice(0, n) : t < ts ? "" : "";
    if (t < ts) {
      const k = el("i", "caret", inner);
      k.style.opacity = n < ask.length && n > 0 ? 1 : Math.floor(t * 2.2) % 2 ? 0 : 1;
    } else {
      const ph = el("span", "soft", inner, `Message ${who}`);
      ph.style.opacity = at(t, ts, 0.3);
    }
    const over = Math.max(0, inner.offsetWidth - line.clientWidth);
    inner.style.transform = `translateX(${-over}px)`;
    const press = at(t, ts - 0.1, 0.1, ease.soft) - at(t, ts, 0.3, ease.soft);
    put(send, { s: 1 - press * 0.16 });
    send.style.opacity = n || press > 0 ? 1 : 0.35;
    const m = spring(t, ts, { dur: 0.75, bounce: 0.16 });
    put(mine, { y: (1 - m) * 190, s: 0.82 + m * 0.18, o: at(t, ts, 0.14) });
    const q = at(t, ts + 0.3, 0.4);
    put(b2, { s: Math.max(0.001, spring(t, ts + 0.3, { dur: 0.6, bounce: 0.3 })), o: q });
    D.forEach((d, k) => put(d, { y: Math.sin(t * 7 - k * 0.9) * -5, o: q * (1 - at(t, ta - 0.1, 0.12)) * (0.5 + 0.5 * Math.sin(t * 7 - k * 0.9)) }));
    words.forEach((s, k) => {
      const v = at(t, wt[k], 0.26, ease.soft);
      s.style.opacity = v;
      s.style.filter = v < 0.98 ? `blur(${(1 - v) * 5}px)` : "";
    });
    if (need > 0) body.style.transform = `translateY(${-need * at(t, ta + (out - ta) * 0.3, Math.max(0.6, (out - ta) * 0.5), ease.io)}px)`;
  };
};
