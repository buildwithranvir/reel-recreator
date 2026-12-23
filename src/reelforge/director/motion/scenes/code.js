// Code or a terminal, typed. props: {kind: "code"|"terminal", name?: "agent.py", lines: ["..."], mark?: [line numbers], cues?}
const KEY = /\b(import|from|def|class|return|if|else|elif|for|while|in|await|async|function|const|let|var|new|try|except|catch|with|as|export|default|not|and|or|None|null|true|false|True|False)\b/;
/** Colours a line: strings, comments, numbers, keywords, calls. */
function paint(s) {
  const out = [];
  const re = /(#.*$|\/\/.*$)|("(?:[^"\\]|\\.)*"?|'(?:[^'\\]|\\.)*'?|`[^`]*`?)|(\b\d[\d_.]*\b)|([A-Za-z_]\w*)(?=\()|([A-Za-z_]\w*)|(\s+|.)/g;
  let m;
  while ((m = re.exec(s)) && m[0]) out.push([m[0], m[1] ? "c" : m[2] ? "s" : m[3] ? "n" : KEY.test(m[0]) && (m[4] || m[5]) ? "k" : m[4] ? "f" : ""]);
  return out;
}
/** Lines too long for the window go on below, a little further in. no: the line each row belongs to. */
function wrapped(lines, most) {
  const L = [], no = [];
  lines.forEach((s, k) => {
    const dent = (s.match(/^\s*/)[0].length || 0) + 4;
    let first = true;
    while (s.length > most) {
      let i = most;
      while (i > most * 0.45 && !/[\s,(.=]/.test(s[i - 1])) i--;
      if (i <= most * 0.45) i = most;
      L.push(s.slice(0, i));
      no.push(first ? k + 1 : -(k + 1));
      s = " ".repeat(Math.min(dent, 12)) + s.slice(i).trimStart();
      first = false;
    }
    L.push(s);
    no.push(first ? k + 1 : -(k + 1));
  });
  return { L, no };
}
export default ({ kind = "code", name, lines = [], mark = [], cues }, c) => {
  const { box, world, el, at, ease, put, spring, typed, tall, out, dur, clamp } = c;
  const W = Math.min(box.w, tall ? 1e4 : 1500), pad = 40, gut = kind === "code" ? 4 : 2;
  const { L, no } = wrapped(lines.slice(0, 14).map(String), Math.floor((W - pad * 2) / (30 * 0.602)) - gut);
  const long = Math.max(24, ...L.map((l) => l.length + gut));
  const fs = clamp(Math.min((W - pad * 2) / (long * 0.602), (box.h - 84 - pad * 1.7) / (L.length * 1.62)), 20, tall ? 42 : 48), lh = fs * 1.62;
  const H = Math.min(box.h, 84 + pad * 1.7 + lh * L.length), x = box.x + (box.w - W) / 2, y = box.y + (box.h - H) / 2;
  const win = el("div", "abs card", world);
  Object.assign(win.style, { left: x + "px", top: y + "px", width: W + "px", height: H + "px", overflow: "hidden", background: "#171b24", border: "1px solid rgba(255,255,255,.12)", color: "#e8ecf5", borderRadius: "28px" });
  win.dataset.fits = 1;
  const bar = el("div", "text", win, name || (kind === "terminal" ? "Terminal" : "main.py"));
  Object.assign(bar.style, { height: "84px", display: "flex", alignItems: "center", padding: `0 ${pad}px`, fontSize: "29px", fontWeight: 600, color: "#aab3c6", background: "#1f2430", borderBottom: "1px solid rgba(255,255,255,.08)" });
  const C = { c: "#7f8aa3", s: "#8fdcae", n: "#ffc46b", k: "#8fb0ff", f: "#ffd98a", "": "#e8ecf5" };
  const rows = L.map((s, k) => {
    const r = el("div", "mono", win);
    Object.assign(r.style, { position: "absolute", left: 0, right: 0, top: 84 + pad * 0.85 + k * lh + "px", height: lh + "px", lineHeight: lh + "px", fontSize: fs + "px", whiteSpace: "pre", padding: `0 ${pad}px` });
    const hot = el("div", "", r);
    Object.assign(hot.style, { position: "absolute", inset: "0 14px", borderRadius: "10px", background: "color-mix(in srgb, var(--accent) 42%, transparent)", transformOrigin: "0 50%" });
    const h = el("span", "", r, kind === "code" ? (no[k] > 0 ? String(no[k]) : "").padStart(2, " ") + "  " : /^\$ /.test(s) ? "" : "");
    Object.assign(h.style, { position: "relative", color: "#5e6880" });
    const body = el("span", "", r);
    body.style.position = "relative";
    const cmd = kind === "code" || /^[$>] /.test(s);
    const chars = [];
    for (const [w, q] of kind === "code" ? paint(s) : [[s, cmd ? "" : "c"]]) for (const ch of w) chars.push(Object.assign(el("i", "", body, ch), {}).style ? (() => { const i = body.lastChild; i.style.fontStyle = "normal"; i.style.color = kind === "terminal" ? (cmd ? "#e8ecf5" : "#a9b4c9") : C[q]; return i; })() : null);
    const car = el("i", "caret", body);
    return { r, hot, chars, car, cmd, s };
  });
  const total = L.reduce((n, s, k) => n + (rows[k].cmd ? s.length + 5 : 6), 0), t0 = 0.55, span = Math.max(0.8, Math.min(dur - 2.1, total / 24)), cps = total / span;
  let u = t0;
  const when = rows.map((q, k) => {
    const s = Math.max(u, (no[k] > 0 && cues?.[no[k] - 1]) || 0);
    u = s + (q.cmd ? (q.s.length + 5) / cps : 6 / cps);
    return s;
  });
  return (t) => {
    const a = spring(t, 0, { dur: 0.95, bounce: 0.12 }), o = at(t, out, 0.42, ease.in);
    put(win, { y: (1 - a) * 130 + o * 80, o: at(t, 0, 0.28) * (1 - o), rx: (1 - a) * 7, s: 0.96 + a * 0.04 });
    let live = -1;
    rows.forEach((q, k) => { if (t >= when[k]) live = k; });
    rows.forEach((q, k) => {
      const n = q.cmd ? typed(q.s, t, when[k], cps * 1.12) : t >= when[k] ? q.s.length : 0;
      q.r.style.opacity = t >= when[k] - 0.02 ? 1 : 0;
      q.chars.forEach((i, j) => (i.style.display = j < n ? "" : "none"));
      q.car.style.display = k === live ? "" : "none";
      q.car.style.opacity = n < q.s.length ? 1 : Math.floor(t * 2.2) % 2 ? 0 : 1;
      const m = mark.includes(Math.abs(no[k])) ? at(t, Math.max(u + 0.1, when[k] + 0.4), 0.5, ease.io) : 0;
      q.hot.style.transform = `scaleX(${m})`;
      q.hot.style.opacity = m ? 1 : 0;
      q.r.style.filter = mark.length && !mark.includes(Math.abs(no[k])) && t > u + 0.1 ? `opacity(${1 - 0.5 * at(t, u + 0.1, 0.5)})` : "";
    });
  };
};
