// A real page in a clean window; the camera goes to the part being talked about.
// props: {url, image, focus?: {x, y, w, h} (0..1 of the picture), phone?: bool, at?: seconds}
export default async ({ url = "", image, focus, phone, at: when }, c) => {
  const { box, world, el, svg, at, ease, put, spring, tall, out, dur, lerp, clamp, cues } = c;
  const img = new Image();
  img.src = image;
  await img.decode().catch(() => 0);
  const ratio = (img.naturalWidth || 16) / (img.naturalHeight || 10), ph = phone ?? ratio < 0.62, bar = ph ? 0 : 76;
  let W = ph ? Math.min(box.w, box.h * 0.49) : box.w, H = ph ? W / 0.49 : Math.min(box.h, W / Math.max(ratio, tall ? 0.9 : 1.55) + bar);
  if (!ph && H - bar < W / ratio && !tall) W = Math.min(W, (H - bar) * Math.max(ratio, 1.6));
  const x = box.x + (box.w - W) / 2, y = box.y + (box.h - H) / 2, win = el("div", "abs card", world);
  Object.assign(win.style, { left: x + "px", top: y + "px", width: W + "px", height: H + "px", overflow: "hidden", borderRadius: ph ? "62px" : "28px", border: ph ? "12px solid #15181f" : "1px solid var(--line)" });
  if (!ph) {
    const b = el("div", "", win);
    Object.assign(b.style, { height: bar + "px", display: "flex", alignItems: "center", padding: "0 26px", background: "var(--card)", borderBottom: "1px solid var(--line)" });
    const u = el("div", "text soft", b, url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, ""));
    Object.assign(u.style, { background: "var(--card2)", borderRadius: "14px", padding: "9px 24px", fontSize: "27px", maxWidth: "100%", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" });
  }
  const view = el("div", "", win), vw = W - (ph ? 24 : 2), vh = H - bar - (ph ? 24 : 2);
  Object.assign(view.style, { position: "relative", width: vw + "px", height: vh + "px", overflow: "hidden", background: "#fff" });
  const pic = el("div", "", view), iw = vw, ih = vw / ratio;
  Object.assign(pic.style, { position: "absolute", left: 0, top: 0, width: iw + "px", height: ih + "px", transformOrigin: "0 0" });
  Object.assign(img.style, { width: "100%", height: "100%", display: "block" });
  pic.appendChild(img);
  let ringE = null, cur = null;
  if (focus) {
    ringE = el("div", "", pic);
    Object.assign(ringE.style, { position: "absolute", left: focus.x * 100 + "%", top: focus.y * 100 + "%", width: focus.w * 100 + "%", height: focus.h * 100 + "%", borderRadius: "14px", boxShadow: "0 0 0 5px var(--accent), 0 0 0 4000px rgba(12,15,24,.46)" });
    cur = svg("svg", { width: 58, height: 58, viewBox: "0 0 24 24", style: "position:absolute;left:0;top:0;filter:drop-shadow(0 6px 10px rgba(0,0,0,.4))" }, view);
    svg("path", { d: "M5 3l14 8.2-6.3 1.5L9.4 19z", fill: "#111", stroke: "#fff", "stroke-width": 1.6, "stroke-linejoin": "round" }, cur);
  }
  // where the view looks: first the top of the page, then the part that matters
  const scr = Math.max(0, ih - vh), z = focus ? clamp(Math.min(0.78 / focus.w, (vh * 0.62) / (focus.h * ih)), 1, 2.6) : 1;
  const end = focus ? { s: z, x: clamp(vw / 2 - (focus.x + focus.w / 2) * iw * z, vw - iw * z, 0), y: clamp(vh / 2 - (focus.y + focus.h / 2) * ih * z, Math.min(0, vh - ih * z), 0) } : { s: 1.03, x: -vw * 0.015, y: -Math.min(scr, vh * 0.9) };
  const go = when ?? (focus ? Math.min(1.5, dur * 0.3) : 0.9), len = focus ? 1.05 : Math.max(1.2, dur - 2.2);
  return (t) => {
    const a = spring(t, 0, { dur: 1, bounce: 0.1 }), o = at(t, out, 0.42, ease.in);
    put(win, { y: (1 - a) * 160 + o * 90, s: 0.94 + a * 0.06, o: at(t, 0, 0.28) * (1 - o), rx: (1 - a) * 8 });
    const k = at(t, go, len, ease.io), s = lerp(1, end.s, k) * (1 + Math.max(0, t - go - len) * 0.004);
    pic.style.transform = `translate(${lerp(0, end.x, k)}px,${lerp(0, end.y, k)}px) scale(${s})`;
    if (ringE) {
      const r = at(t, go + len * 0.7, 0.45, ease.soft);
      ringE.style.opacity = r;
      ringE.style.transform = `scale(${1.12 - r * 0.12})`;
      const fx = lerp(vw * 0.72, end.x + (focus.x + focus.w * 0.72) * iw * s, k), fy = lerp(vh * 0.86, end.y + (focus.y + focus.h * 0.7) * ih * s, k);
      const tap = at(t, go + len + 0.05, 0.12) - at(t, go + len + 0.17, 0.25);
      cur.style.transform = `translate(${fx}px,${fy}px) scale(${1 - tap * 0.18})`;
      cur.style.opacity = at(t, 0.5, 0.3);
    }
  };
};
