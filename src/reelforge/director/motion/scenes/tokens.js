// How a model reads: a sentence falls apart into tokens, each becomes a number. props: {text, label?}
export default ({ text, label = "tokens" }, c) => {
  const { box, world, el, at, ease, put, spring, tall, out, dur, rnd, fit, lerp } = c;
  // cut the way tokenizers do: common words whole, long ones in pieces
  const T = [];
  for (const w of text.split(/\s+/).filter(Boolean).slice(0, 16)) {
    const m = w.match(/^([\p{L}\p{M}]+|\p{N}+)?(.*)$/u), core = m[1] || "", tail = m[2] || "";
    if (core.length > 7) {
      const k = Math.ceil(core.length / Math.ceil(core.length / 5));
      for (let i = 0; i < core.length; i += k) T.push({ s: core.slice(i, i + k), head: i === 0 });
    } else if (core) T.push({ s: core, head: true });
    if (tail) T.push({ s: tail, head: !core });
  }
  const wrap = el("div", "abs display", world);
  Object.assign(wrap.style, { left: box.x + "px", width: box.w + "px", display: "flex", flexWrap: "wrap", justifyContent: "center", rowGap: ".62em", lineHeight: 1.1, letterSpacing: "-.03em" });
  const P = T.map((q) => {
    const b = el("div", "", wrap);
    Object.assign(b.style, { position: "relative", margin: "0 .2em", padding: ".1em 0", minWidth: ".74em", textAlign: "center" });
    const back = el("div", "card", b);
    Object.assign(back.style, { position: "absolute", inset: "-.02em -.15em", borderRadius: ".2em" });
    const x = el("div", "", b, q.s);
    x.style.position = "relative";
    const id = el("div", "mono", b, String(100 + Math.floor(rnd(q.s.length * 7 + q.s.charCodeAt(0)) * 49000)));
    Object.assign(id.style, { position: "absolute", left: "50%", top: "118%", fontSize: tall ? "27px" : "28px", letterSpacing: 0, color: "var(--accent)", fontWeight: 600 });
    id._w = id.offsetWidth;
    return { b, back, x, id, head: q.head };
  });
  fit(wrap, box.w, box.h * 0.7, tall ? 104 : 118, 46);
  const n = el("div", "abs display", world);
  Object.assign(n.style, { left: box.x + "px", width: box.w + "px", textAlign: "center", fontSize: tall ? "76px" : "72px" });
  const nh = 110, H = wrap.offsetHeight + 80 + nh, y = box.y + (box.h - H) / 2;
  wrap.style.top = y + "px";
  n.style.top = y + H - nh + 24 + "px";
  // each piece starts closed up as plain text, then the pieces part
  const em = parseFloat(getComputedStyle(wrap).fontSize), lines = {};
  P.forEach((p) => (lines[p.b.offsetTop] ||= []).push(p));
  for (const L of Object.values(lines)) {
    const wide = L.map((p) => p.x.firstChild ? (() => { const r = document.createRange(); r.selectNodeContents(p.x); return r.getBoundingClientRect().width; })() : 0);
    const total = wide.reduce((a, b) => a + b, 0) + L.filter((p, k) => k && p.head).length * em * 0.24;
    let x = box.w / 2 - total / 2;
    L.forEach((p, k) => {
      if (k && p.head) x += em * 0.24;
      p.shut = x + wide[k] / 2 - (p.b.offsetLeft + p.b.offsetWidth / 2);
      x += wide[k];
    });
  }
  const split = Math.min(1.25, dur * 0.28);
  return (t) => {
    const o = at(t, out, 0.4, ease.in);
    P.forEach((p, k) => {
      const inn = at(t, 0.05 + k * 0.035, 0.55), s = spring(t, split + k * 0.05, { dur: 0.8, bounce: 0.3 }), a = at(t, split + k * 0.05, 0.3);
      put(p.b, { x: lerp(p.shut, 0, s), y: (1 - inn) * 40 - o * 50 + Math.sin(t * 1.3 + k) * 2.5 * s, o: inn * (1 - o) });
      put(p.back, { s: 0.7 + 0.3 * s, o: a });
      const d = at(t, split + 0.75 + k * 0.05, 0.4);
      p.id.style.transform = `translate(${-p.id._w / 2}px, ${(1 - d) * -18}px)`;
      p.id.style.opacity = d;
    });
    const c1 = at(t, split + 0.5, 0.9);
    n.textContent = `${Math.round(P.length * c1)} ${label}`;
    put(n, { y: (1 - at(t, split + 0.5, 0.6)) * 40, o: at(t, split + 0.5, 0.3) * (1 - o) });
  };
};
