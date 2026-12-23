import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api, netError, type BoardGraphic, type BoardLine, type EditOp, type MadeVideo, type VideoBoard, type VideoShape } from "../api";

const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
type Pick = { kind: "graphic" | "line" | "sub"; id: string } | null;
const field = "w-full min-w-0 rounded-xl border-2 border-white/25 bg-white/10 px-3 py-2 text-white placeholder:text-white/60 hover:border-white/50";
const who = (v: MadeVideo) => (v.who === "kimi" ? "Kimi" : "Gemma");
const small = "btn disabled:opacity-45 hover:bg-white/15";

/** While the script is still being read, the timeline has no graphics or subtitles yet. */
const whole = (x: Partial<VideoBoard>): VideoBoard | null =>
  x.lines && x.film?.length && x.seconds ? ({ graphics: [], wave: [], requests: [], clips: [], ...x } as VideoBoard) : null;

/** The video as an editor sees it. It fills up while the tool works, and everything in it can be changed. */
export default function Board({ v, act }: { v: MadeVideo; act: (p: Promise<unknown>) => void }) {
  const [b, setB] = useState<VideoBoard | null>(null);
  const [t, setT] = useState(0);
  const [sel, setSel] = useState<Pick>(null);
  const [shape, setShape] = useState<VideoShape>(v.shapes[0]);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const film = useRef<HTMLVideoElement>(null);
  const working = v.state === "working" || v.state === "waiting";

  const load = useCallback(() => api.videoBoard(v.id).then((x) => setB(whole(x))).catch(() => undefined), [v.id]);
  useEffect(() => {
    load();
    if (!working) return;
    const i = window.setInterval(load, 1500);
    return () => window.clearInterval(i);
  }, [load, working, v.file]);

  const send = async (p: Promise<VideoBoard>) => {
    setBusy(true);
    setErr("");
    try {
      setB(whole(await p));
      return true;
    } catch (e) {
      const x = netError(e);
      setErr(`${x.message} ${x.fix ?? ""}`);
      return false;
    } finally {
      setBusy(false);
    }
  };
  const edit = (op: EditOp) => send(api.videoEdit(v.id, op));
  const ask = async (text: string) => {
    const ok = await send(api.videoAsk(v.id, text));
    act(Promise.resolve());
    return ok;
  };
  const go = (s: number) => {
    setT(s);
    if (film.current) film.current.currentTime = s;
  };

  if (!b) return working ? <p className="mt-8 text-white/75">The timeline appears here as soon as your clips were listened to.</p> : null;
  const open = b.v - b.made;
  const ready = v.files.includes(shape);
  return (
    <section className="mt-9" aria-labelledby="board-h" data-testid="board">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
        <h3 id="board-h" className="display text-[26px]">Timeline</h3>
        <div className="flex flex-wrap items-center gap-3">
          {v.shapes.length > 1 && v.shapes.map((s) => (
            <button key={s} type="button" aria-pressed={s === shape} className={s === shape ? "font-semibold underline underline-offset-4" : "hover:underline"} onClick={() => setShape(s)}>{s === "wide" ? "YouTube" : "Reels"}</button>
          ))}
          <button type="button" className={small} disabled={!b.undo || busy} onClick={() => edit({ do: "undo" })}>Undo</button>
          {open > 0 && !working && (
            <button type="button" data-testid="apply" className="btn border-sun bg-sun text-ink hover:border-white hover:bg-white" onClick={() => act(api.videoDo(v.id, "start"))}>Make the changes</button>
          )}
        </div>
      </div>
      <p className="mt-1.5 min-h-6 text-white/75" role="status">
        {err ? <span className="font-semibold text-sun">{err}</span>
          : open > 0 ? (working ? (ready ? "Your changes are being made. The video below is still the one from before." : "") : "Changed, but not in the video yet. Press “Make the changes” when you are ready.") : ""}
      </p>
      <div className="mt-3 grid gap-6 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <Preview v={v} b={b} t={t} shape={shape} film={film} onTime={setT} ready={ready} />
        <Inspector key={sel ? `${sel.kind}${sel.id}` : "none"} v={v} b={b} sel={sel} shape={shape} edit={edit} busy={busy} />
      </div>
      <Tracks v={v} b={b} t={t} shape={shape} sel={sel} onGo={go} onPick={(s, at) => (setSel(s), go(at))} />
      <Ask v={v} b={b} ask={ask} busy={busy} working={working} />
      <LeftOut b={b} edit={edit} busy={busy} />
    </section>
  );
}

function Preview({ v, b, t, shape, film, onTime, ready }: { v: MadeVideo; b: VideoBoard; t: number; shape: VideoShape; film: React.RefObject<HTMLVideoElement | null>; onTime: (t: number) => void; ready: boolean }) {
  useEffect(() => {
    let id = 0;
    const tick = () => {
      if (film.current && !film.current.paused) onTime(film.current.currentTime);
      id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, [film, onTime]);
  const box = `mx-auto overflow-hidden rounded-2xl bg-black ${shape === "wide" ? "aspect-video w-full" : "aspect-[9/16] h-[56vh] max-h-[560px]"}`;
  if (ready) return <div className={box}><video key={v.file} ref={film} controls playsInline preload="metadata" className="h-full w-full" src={api.videoUrl(v.id, shape, false, v.file)} onSeeked={(e) => onTime(e.currentTarget.currentTime)} /></div>;
  const g = b.graphics.find((x) => x.a <= t && t < x.b && x.files[shape]);
  const p = b.film.find((x) => x.a <= t && t < x.b) ?? b.film[0];
  const s = b.subtitles_on ? b.subtitles?.[shape]?.find((x) => x.a <= t && t < x.b) : undefined;
  return (
    <div className={`relative ${box}`} data-testid="still">
      {g ? <Graphic v={v} g={g} shape={shape} at={t - g.a} /> : <img alt="" className="h-full w-full object-cover" src={api.videoFrame(v.id, p.clip, Math.round((p.from + Math.max(0, Math.min(t, p.b) - p.a)) * 2) / 2)} />}
      {s && !g && <p className="absolute inset-x-4 bottom-[7%] text-center text-[clamp(15px,1.7vw,24px)] font-semibold [text-shadow:0_1px_6px_#000]">{s.text}</p>}
      <p className="absolute left-3 top-3 rounded-lg bg-black/70 px-2.5 py-1">Still picture. The film comes at the end.</p>
    </div>
  );
}

/** One finished graphic, at one moment of it; or playing by itself. */
function Graphic({ v, g, shape, at }: { v: MadeVideo; g: BoardGraphic; shape: VideoShape; at?: number }) {
  const r = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    if (r.current && at !== undefined) r.current.currentTime = at;
  }, [at]);
  return <video ref={r} muted playsInline preload="auto" className="h-full w-full object-contain" src={api.videoGraphic(v.id, g.id, shape, g.files[shape] ?? "")} onLoadedMetadata={(e) => (e.currentTarget.currentTime = at ?? 0)} />;
}

/** Small pictures come two at a time: a browser opens only six connections, and the film must not wait for them. */
const there = new Set<string>();
const queue: { url: string; done: () => void }[] = [];
let loading = 0;
function next() {
  while (loading < 2 && queue.length) {
    const q = queue.shift()!;
    if (there.has(q.url)) {
      q.done();
      continue;
    }
    loading++;
    const i = new Image();
    i.onload = i.onerror = (e) => {
      loading--;
      if (typeof e !== "string" && e.type === "load") {
        there.add(q.url);
        q.done();
      }
      next();
    };
    i.src = q.url;
  }
}
function useStill(url: string): React.CSSProperties {
  const [, show] = useState("");
  useEffect(() => {
    if (!url || there.has(url)) return;
    const q = { url, done: () => show(url) };
    queue.push(q);
    next();
    return () => {
      const k = queue.indexOf(q);
      if (k >= 0) queue.splice(k, 1);
    };
  }, [url]);
  return url && there.has(url) ? { backgroundImage: `url("${url}")` } : {};
}
function Still({ url }: { url: string }) {
  return <span aria-hidden className="absolute inset-0 bg-cover bg-center" style={useStill(url)} />;
}

const ROW = "relative border-t border-white/15";

function Tracks({ v, b, t, shape, sel, onGo, onPick }: { v: MadeVideo; b: VideoBoard; t: number; shape: VideoShape; sel: Pick; onGo: (t: number) => void; onPick: (s: Pick, at: number) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState(900);
  const [zoom, setZoom] = useState(1);
  useLayoutEffect(() => {
    const o = new ResizeObserver(([e]) => setRoom(e.contentRect.width));
    if (box.current) o.observe(box.current);
    return () => o.disconnect();
  }, []);
  const px = Math.max(room / b.seconds, 7) * zoom;
  const at = (a: number, z: number) => ({ left: a * px, width: Math.max(3, (z - a) * px - 2) });
  useEffect(() => {  // the playhead never leaves the picture
    const x = box.current;
    if (x && (t * px < x.scrollLeft || t * px > x.scrollLeft + x.clientWidth - 30)) x.scrollLeft = Math.max(0, t * px - x.clientWidth / 3);
  }, [t, px]);
  const said = b.lines.filter((x) => x.keep && x.at !== null).sort((x, y) => x.at! - y.at!);
  const every = [1, 2, 5, 10, 15, 30, 60, 120].find((s) => s * px >= 56) ?? 300;
  const on = (kind: string, id: string) => (sel?.kind === kind && sel.id === id ? "outline-3 outline-white z-10" : "");
  const doing = v.progress?.log?.at(-1);
  return (
    <div className="mt-6">
      <div className="mb-2 flex items-center justify-between gap-4">
        <p className="tabular-nums"><b className="font-semibold">{clock(t)}</b> <span className="text-white/75">of {clock(b.seconds)}</span></p>
        <div className="flex items-center gap-2">
          <button type="button" className={`${small} w-10 !px-0`} aria-label="Show more of the timeline" disabled={zoom <= 1} onClick={() => setZoom(zoom / 2)}>−</button>
          <button type="button" className={`${small} w-10 !px-0`} aria-label="Look closer at the timeline" disabled={zoom >= 8} onClick={() => setZoom(zoom * 2)}>+</button>
        </div>
      </div>
      <div ref={box} className="overflow-x-auto rounded-2xl bg-black/40 pb-2" data-testid="tracks">
        <div className="relative" style={{ width: b.seconds * px }}>
          <div className="relative h-8 cursor-pointer" onClick={(e) => onGo(Math.min(b.seconds - 0.05, (e.clientX - e.currentTarget.getBoundingClientRect().left) / px))}>
            {Array.from({ length: Math.ceil(b.seconds / every) }, (_, i) => <span key={i} className="absolute top-1.5 border-l border-white/40 pl-1.5 text-[14px] leading-4 tabular-nums text-white/75" style={{ left: i * every * px }}>{clock(i * every)}</span>)}
          </div>
          <div className={`${ROW} h-[72px]`} role="group" aria-label="Graphics">
            {b.graphics.map((g) => (
              <button key={g.id} type="button" data-testid="block-graphic" title={g.see || g.text} onClick={() => onPick({ kind: "graphic", id: g.id }, g.a + (g.b - g.a) * 0.7)} style={at(g.a, g.b)}
                className={`absolute inset-y-1.5 overflow-hidden rounded-lg text-left text-[14px] leading-tight ${on("graphic", g.id)} ${g.leaving || g.state === "gone" ? "border-2 border-dashed border-white/40 text-white/75" : g.state === "done" ? "bg-sun text-ink" : g.state === "making" ? "bg-sun/35 text-white" : "border-2 border-dashed border-sun/70 text-white"}`}>
                {g.files[shape] && !g.leaving && g.state !== "gone"
                  ? <Still url={`${api.videoGraphic(v.id, g.id, shape, g.files[shape]!)}&still=true`} />
                  : <span className="block p-1.5">{g.leaving || g.state === "gone" ? "Removed" : g.state === "making" ? doing?.what ?? "Being made" : g.state === "empty" ? "You are seen" : "Graphic, waiting"}</span>}
              </button>
            ))}
          </div>
          <div className={`${ROW} h-[64px]`} role="group" aria-label="You talking">
            {said.map((x, i) => {
              const end = said[i + 1]?.at ?? b.seconds;
              return (
                <button key={x.id} type="button" data-testid="block-line" title={x.text} onClick={() => onPick({ kind: "line", id: x.id }, x.at! + 0.05)} style={at(x.at!, end)}
                  className={`absolute inset-y-1.5 overflow-hidden rounded-lg bg-white/20 text-left text-[14px] leading-tight ${on("line", x.id)} ${x.wanted ? "" : "opacity-30"}`}>
                  <Still url={(end - x.at!) * px >= 40 ? api.videoFrame(v.id, x.clip, Math.round((x.from + 0.5) * 2) / 2) : ""} />
                  <span className="absolute inset-x-0 bottom-0 truncate bg-black/65 px-1.5 py-0.5">{x.text}</span>
                </button>
              );
            })}
          </div>
          <div className={`${ROW} h-[42px] ${b.subtitles_on ? "" : "opacity-35"}`} role="group" aria-label="Subtitles">
            {b.subtitles?.[shape]?.map((s, i) => (
              <button key={`${s.a}`} type="button" data-testid="block-sub" title={s.text} onClick={() => onPick({ kind: "sub", id: String(i) }, s.a + 0.05)} style={at(s.a, s.b)}
                className={`absolute inset-y-1.5 truncate rounded-md bg-white/20 px-1.5 text-left text-[14px] hover:bg-white/35 ${on("sub", String(i))}`}>{s.text}</button>
            ))}
          </div>
          {!!b.broll?.length && (
            <div className={`${ROW} h-[40px]`} role="group" aria-label="Extra clips">
              {b.broll.map((x) => <span key={x.a} title={x.name} style={at(x.a, x.b)} className="absolute inset-y-1.5 truncate rounded-md bg-mint px-1.5 text-[14px] leading-7 text-ink">{x.name}</span>)}
            </div>
          )}
          <Wave b={b} px={px} />
          <span aria-hidden className="pointer-events-none absolute inset-y-0 z-20 w-0.5 bg-now" style={{ left: t * px }} />
        </div>
      </div>
      <p className="mt-2 text-white/75">From top to bottom: graphics, you, subtitles{b.broll?.length ? ", extra clips" : ""}, your voice. Click anything to change it.</p>
    </div>
  );
}

function Wave({ b, px }: { b: VideoBoard; px: number }) {
  const w = b.seconds * px;
  const d = useMemo(() => b.wave.map((x, i) => `M${((i + 0.5) / b.wave.length) * w} ${20 - x * 0.18}V${20 + x * 0.18}`).join(""), [b.wave, w]);
  return <svg className={`${ROW} block h-10`} width={w} height={40} role="img" aria-label="Your voice"><path d={d} stroke="var(--color-mint)" strokeWidth={Math.max(1, px / 10 - 1)} /></svg>;
}

function Inspector({ v, b, sel, shape, edit, busy }: { v: MadeVideo; b: VideoBoard; sel: Pick; shape: VideoShape; edit: (op: EditOp) => Promise<boolean>; busy: boolean }) {
  const box = "min-w-0 rounded-2xl bg-white/10 p-5 [overflow-wrap:anywhere]";
  if (sel?.kind === "graphic") {
    const g = b.graphics.find((x) => x.id === sel.id);
    if (g) return <div className={box} data-testid="inspector"><OfGraphic v={v} g={g} n={b.graphics.indexOf(g) + 1} shape={shape} edit={edit} busy={busy} /></div>;
  }
  if (sel?.kind === "line") {
    const x = b.lines.find((q) => q.id === sel.id);
    if (x) return <div className={box} data-testid="inspector"><OfLine x={x} b={b} edit={edit} busy={busy} /></div>;
  }
  if (sel?.kind === "sub") {
    const s = b.subtitles?.[shape]?.[+sel.id];
    if (s) return <div className={box} data-testid="inspector"><OfSubtitle key={s.text} text={s.text} on={b.subtitles_on} save={(text) => edit({ do: "words", ids: s.ids, text })} turn={() => edit({ do: "subtitles", on: !b.subtitles_on })} busy={busy} /></div>;
  }
  return (
    <div className={box}>
      <h4 className="title">Nothing chosen</h4>
      <p className="mt-2 text-white/75">Click a graphic, a line or a subtitle in the timeline to change it here. Or write below what you want changed.</p>
    </div>
  );
}

function OfGraphic({ v, g, n, shape, edit, busy }: { v: MadeVideo; g: BoardGraphic; n: number; shape: VideoShape; edit: (op: EditOp) => Promise<boolean>; busy: boolean }) {
  const [wish, setWish] = useState("");
  const [words, setWords] = useState<Record<string, string>>({});
  const gone = g.state === "gone" || g.leaving;
  const changed = Object.entries(words).some(([k, x]) => x !== g.words[k]);
  return (
    <>
      <div className="flex items-baseline justify-between gap-4">
        <h4 className="title">Graphic {n}</h4>
        <button type="button" className="font-semibold hover:underline" disabled={busy} onClick={() => edit({ do: "graphic_gone", id: g.id, gone: !gone })}>{gone ? "Bring it back" : "Remove"}</button>
      </div>
      <p className="mt-1.5 text-white/75">While you say: “{g.text}”</p>
      {g.note && <p className="mt-2 font-semibold">{g.note}</p>}
      {!gone && (
        <>
          {g.files[shape] && <video key={g.files[shape]} controls muted preload="metadata" className="mt-3 max-h-[220px] w-full rounded-xl bg-black" src={api.videoGraphic(v.id, g.id, shape, g.files[shape]!)} />}
          <form className="mt-4" onSubmit={async (e) => (e.preventDefault(), (await edit({ do: "graphic_ask", id: g.id, text: wish })) && setWish(""))}>
            <label className="font-semibold" htmlFor="wish">Tell {who(v)} what to change</label>
            <textarea id="wish" rows={2} className={`${field} mt-1.5`} value={wish} placeholder="Show a laptop instead of a phone" onChange={(e) => setWish(e.target.value)} />
            <div className="mt-2 flex flex-wrap gap-3">
              <button type="submit" className={small} disabled={busy || !wish.trim()}>Change it</button>
              <button type="button" className={small} disabled={busy} onClick={() => edit({ do: "graphic_new", id: g.id })}>Try another idea</button>
            </div>
          </form>
          {!!g.asked?.length && <p className="mt-3 text-white/75">You asked for: {g.asked.map((x) => `“${x}”`).join(", ")}</p>}
          {Object.keys(g.words).length > 0 && (
            <details className="mt-4">
              <summary className="font-semibold">Change the words in it</summary>
              <form className="mt-2 grid gap-2" onSubmit={async (e) => (e.preventDefault(), (await edit({ do: "graphic_words", id: g.id, words: { ...g.words, ...words } })) && setWords({}))}>
                {Object.entries(g.words).map(([k, x]) => <input key={k} aria-label={k === "title" ? "Headline" : `Words: ${x}`} maxLength={64} className={field} value={words[k] ?? x} onChange={(e) => setWords({ ...words, [k]: e.target.value })} />)}
                <p className="text-white/75">Stars around a word give it your colour: *word*</p>
                <button type="submit" className={`${small} justify-self-start`} disabled={busy || !changed}>Save the words</button>
              </form>
            </details>
          )}
        </>
      )}
    </>
  );
}

function OfLine({ x, b, edit, busy }: { x: BoardLine; b: VideoBoard; edit: (op: EditOp) => Promise<boolean>; busy: boolean }) {
  const [wish, setWish] = useState("");
  return (
    <>
      <div className="flex items-baseline justify-between gap-4">
        <h4 className="title">What you say</h4>
        <button type="button" className="font-semibold hover:underline" disabled={busy} onClick={() => edit({ do: "line", id: x.id, keep: !x.wanted })}>{x.wanted ? "Cut it out" : "Keep it"}</button>
      </div>
      <p className="mt-2">“{x.text}”</p>
      <p className="mt-2 text-white/75">From {b.clips[x.clip]}, at {clock(x.from)}</p>
      <form className="mt-4" onSubmit={async (e) => (e.preventDefault(), (await edit({ do: "add", line: x.id, text: wish })) && setWish(""))}>
        <label className="font-semibold" htmlFor="add">Add a graphic here</label>
        <textarea id="add" rows={2} className={`${field} mt-1.5`} value={wish} placeholder="What should it show? Leave empty and the AI decides." onChange={(e) => setWish(e.target.value)} />
        <button type="submit" className={`${small} mt-2`} disabled={busy || !x.wanted}>Add it</button>
      </form>
    </>
  );
}

function OfSubtitle({ text, on, save, turn, busy }: { text: string; on: boolean; save: (t: string) => Promise<boolean>; turn: () => void; busy: boolean }) {
  const [x, setX] = useState(text);
  return (
    <form onSubmit={(e) => (e.preventDefault(), save(x))}>
      <div className="flex items-baseline justify-between gap-4">
        <label className="title" htmlFor="sub">Subtitle</label>
        <button type="button" className="font-semibold hover:underline" disabled={busy} onClick={turn}>{on ? "Turn all subtitles off" : "Turn subtitles on"}</button>
      </div>
      <input id="sub" className={`${field} mt-3`} value={x} onChange={(e) => setX(e.target.value)} />
      <button type="submit" className={`${small} mt-3`} disabled={busy || x.trim() === text}>Save</button>
    </form>
  );
}

function Ask({ v, b, ask, busy, working }: { v: MadeVideo; b: VideoBoard; ask: (t: string) => Promise<boolean>; busy: boolean; working: boolean }) {
  const [text, setText] = useState("");
  const last = b.requests.slice(-5).reverse();
  return (
    <form className="mt-7" data-testid="ask" onSubmit={async (e) => (e.preventDefault(), (await ask(text)) && setText(""))}>
      <label htmlFor={`ask-${v.id}`} className="title">Ask for any change</label>
      <div className="mt-2 flex flex-wrap gap-3">
        <input id={`ask-${v.id}`} className={`${field} h-[52px] flex-1 basis-[280px] text-[17px]`} value={text} maxLength={600} placeholder="Make graphic 2 simpler and cut the line about RAM" onChange={(e) => setText(e.target.value)} />
        <button type="submit" className="btn h-[52px] border-sun bg-sun px-7 text-[17px] text-ink hover:border-white hover:bg-white" disabled={busy || !text.trim()}>Ask {who(v)}</button>
      </div>
      <p className="mt-2 text-white/75">English or Hindi. It can cut or bring back lines, change, add or remove graphics, fix subtitles, and change the graphics' colour.{working ? " It reads your request when the graphic it is making is done." : ""}</p>
      {last.length > 0 && (
        <ul className="mt-3 space-y-2" data-testid="requests">
          {last.map((r) => (
            <li key={r.id} className="border-t border-white/15 pt-2 [overflow-wrap:anywhere]">
              “{r.text}”
              <span className="block text-white/75">{r.state === "waiting" ? `Waiting for ${who(v)}` : r.answer}</span>
            </li>
          ))}
        </ul>
      )}
    </form>
  );
}

function LeftOut({ b, edit, busy }: { b: VideoBoard; edit: (op: EditOp) => Promise<boolean>; busy: boolean }) {
  const L = b.lines.filter((x) => !x.keep || !x.wanted);
  if (!L.length) return null;
  return (
    <details className="mt-6" data-testid="left-out">
      <summary className="font-semibold">{L.length === 1 ? "1 line was" : `${L.length} lines were`} left out</summary>
      <ul className="mt-2">
        {L.map((x) => (
          <li key={x.id} className="flex items-baseline justify-between gap-5 border-t border-white/15 py-2">
            <span className="min-w-0 [overflow-wrap:anywhere]">“{x.text}”<span className="block text-white/75">{x.why ? x.why.charAt(0).toUpperCase() + x.why.slice(1) : "You took it out"}</span></span>
            <button type="button" className="shrink-0 font-semibold hover:underline" disabled={busy} onClick={() => edit({ do: "line", id: x.id, keep: !x.wanted })}>{x.wanted ? "Leave it out" : "Bring it back"}</button>
          </li>
        ))}
      </ul>
    </details>
  );
}
