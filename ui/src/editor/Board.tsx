import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api, netError, type BoardGraphic, type BoardLine, type EditOp, type MadeVideo, type ShelfItem, type VideoBoard, type VideoShape } from "../api";
import { big, clock, SHAPES, Switch, type Act } from "./bits";
import { calm, MOVE, OUT } from "./motion";
import { steadily } from "../steady";

type Pick = { kind: "graphic" | "line" | "sub"; id: string } | null;
const field = "w-full min-w-0 rounded-xl border-2 border-white/25 bg-white/10 px-3 py-2 text-white placeholder:text-white/60 hover:border-white/50";
const small = "btn press disabled:opacity-45 hover:bg-white/15";
const gone = (g: BoardGraphic) => g.leaving || g.state === "gone";
/** The start and end screen are graphics too, only nothing is said while they are shown. */
const screen = (g: BoardGraphic) => (g.id === "start" ? "Start screen" : g.id === "end" ? "End screen" : null);
const titled = (b: VideoBoard, g: BoardGraphic) => screen(g) ?? `Graphic ${b.graphics.filter((x) => !screen(x)).indexOf(g) + 1}`;

/** While the script is still being read, the timeline has no graphics or subtitles yet. */
export const whole = (x: Partial<VideoBoard>): VideoBoard | null =>
  x.lines && x.film?.length && x.seconds ? ({ graphics: [], wave: [], requests: [], clips: [], ...x } as VideoBoard) : null;

/**
 * From where to where the timeline runs, in speech time, and where the film itself begins and ends. A screen that is still
 * being made counts already. One that was taken out keeps its place in the timeline, so it can be brought back.
 */
function span(b: VideoBoard, shape: VideoShape) {
  const start = b.graphics.find((g) => g.id === "start");
  const end = b.graphics.find((g) => g.id === "end");
  const before = start ? Math.max(0, -start.a) : 0;
  const after = end ? Math.max(0, end.b - b.seconds) : 0;
  const first = -(b.lead?.[shape] ?? (start && !gone(start) ? before : 0));
  const last = b.seconds + (b.tail?.[shape] ?? (end && !gone(end) ? after : 0));
  return { first, last, from: Math.min(first, -before), to: Math.max(last, b.seconds + after) };
}

/**
 * The video as an editor sees it: the picture, what is chosen, and the strip with everything in it. It fills up while the
 * tool works, and everything in it can be changed.
 */
export default function Board({ v, act, clips, side, before, log, close, first = null, from = 0 }: {
  v: MadeVideo;
  act: Act;
  clips: ShelfItem[];
  /** shown beside the picture while nothing is chosen (what is being done now) */
  side?: React.ReactNode;
  /** shown until there is a timeline */
  before?: React.ReactNode;
  /** stands beside the box for requests while it works */
  log?: React.ReactNode;
  close?: (at: number) => void;
  /** the timeline, when it was read already */
  first?: VideoBoard | null;
  /** where the film stood when this was opened, in seconds of the film */
  from?: number;
}) {
  const [b, setB] = useState<VideoBoard | null>(first);
  const [t, setT] = useState(0);
  const [sel, setSel] = useState<Pick>(null);
  const [shape, setShape] = useState<VideoShape>(v.files[0] ?? v.shapes[0]);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [wish, setWish] = useState("");
  const [cut, setCut] = useState(false); // the strip is being cut in front of your eyes
  const [fresh, setFresh] = useState<string | null>(null); // a graphic that was finished just now
  const film = useRef<HTMLVideoElement>(null);
  const empty = useRef(false);
  const known = useRef<Set<string> | null>(null);
  const touched = useRef(false);
  const working = v.state === "working" || v.state === "waiting";
  const lead = b?.lead?.[shape] ?? 0;

  const load = useCallback(
    () =>
      api
        .videoBoard(v.id)
        .then((x) => {
          const n = whole(x);
          if (!n) empty.current = true;
          else if (empty.current) {
            empty.current = false;
            setCut(true);
          }
          setB(n);
        })
        .catch(() => undefined),
    [v.id],
  );
  useEffect(() => {
    load();
    if (!working) return;
    return steadily(load, 1500);
  }, [load, working, v.file]);

  // while it works and you touch nothing, the picture follows the work
  const making = working ? b?.graphics.find((g) => g.state === "making") : undefined;
  useEffect(() => {
    if (making && !touched.current) setT(making.a + 0.4);
  }, [making?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!b || !working) return;
    const done = b.graphics.filter((g) => g.state === "done" && g.files[shape]).map((g) => g.id);
    const news = known.current && done.find((id) => !known.current!.has(id));
    known.current = new Set(done);
    if (news && !touched.current && !calm()) setFresh(news);
  }, [b, working, shape]);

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
  const ask = async () => {
    const ok = await send(api.videoAsk(v.id, wish));
    act(Promise.resolve());
    if (ok) setWish("");
  };
  const go = (s: number) => {
    touched.current = true;
    setFresh(null);
    setT(s);
    if (film.current) film.current.currentTime = Math.max(0, s + lead);
  };

  if (!b) return <>{before}</>;
  const open = b.v - b.made;
  const ready = v.files.includes(shape);
  const asking = <Ask v={v} b={b} text={wish} setText={setWish} ask={ask} busy={busy} working={working} />;
  const chosen = sel && <Inspector key={`${sel.kind}${sel.id}`} v={v} b={b} sel={sel} shape={shape} edit={edit} busy={busy} close={() => setSel(null)} />;
  return (
    <section aria-labelledby="board-h" className="max-lg:flex max-lg:flex-col" data-testid="board" onKeyDown={(e) => e.key === "Escape" && setSel(null)}>
      <div className="mb-3 flex min-h-10 flex-wrap items-center justify-between gap-x-6 gap-y-2">
        <h3 id="board-h" className={working ? "title" : `display min-w-0 [overflow-wrap:anywhere] ${big(v.name, "text-[clamp(24px,2.6vw,34px)]")}`}>{working ? "Your video so far" : close ? `Change “${v.name}”` : "What is there so far"}</h3>
        <div className="flex flex-wrap items-center gap-3">
          {v.shapes.length > 1 && <Switch label="Shape" all={v.shapes.map((s) => [s, SHAPES[s]] as const)} on={shape} pick={setShape} />}
          {open > 0 && !working && <p className="come text-sun" role="status">{open === 1 ? "1 change is" : `${open} changes are`} not in the video yet</p>}
          {(b.undo || !working) && <button type="button" className={small} disabled={!b.undo || busy} onClick={() => edit({ do: "undo" })}>Undo</button>}
          {open > 0 && !working && <button type="button" data-testid="apply" className="go press come !h-10" onClick={() => act(api.videoDo(v.id, "start"))}>Make the changes</button>}
          {close && <button type="button" className={small} data-testid="open-board" onClick={() => close((film.current?.currentTime ?? 0))}>Close</button>}
        </div>
      </div>
      {err && <p role="alert" className="come mb-3 rounded-lg bg-[#fdecea] px-4 py-2.5 text-[#8c1a12]">{err}</p>}
      {open > 0 && working && ready && <p className="mb-3 text-white/75" role="status">Your changes are being made. The video here is still the one from before.</p>}
      {/* on a narrow screen the timeline comes right after the picture, and what is chosen under it */}
      <div className="max-lg:contents lg:grid lg:grid-cols-[minmax(0,1.6fr)_minmax(290px,1fr)] lg:gap-5">
        <Preview v={v} b={b} t={t} shape={shape} film={film} onTime={setT} ready={ready} lead={lead} from={from} fresh={fresh} onSeen={() => setFresh(null)} />
        {/* what is chosen lies over what was there, so the timeline you pressed never jumps away */}
        <div className={`relative min-w-0 max-lg:mt-5 lg:min-h-[340px] ${sel || !side ? "max-lg:order-2" : ""}`}>
          {chosen && <div className="thin lg:absolute lg:inset-0 lg:z-10 lg:overflow-y-auto lg:rounded-xl">{chosen}</div>}
          <div className={`${sel ? "max-lg:hidden lg:invisible" : ""} ${side ? "" : "thin lg:absolute lg:-inset-1 lg:overflow-y-auto lg:p-1"}`}>{side ?? asking}</div>
        </div>
      </div>
      <Tracks v={v} b={b} t={t} shape={shape} sel={sel} onGo={go} onPick={(s, at) => (setSel(s), go(at))} clips={clips} cut={cut} onCut={() => setCut(false)} />
      {side && <div className="mt-8 grid max-lg:order-3 gap-x-10 gap-y-8 lg:grid-cols-2">{asking}{log}</div>}
      <Writing b={b} edit={edit} busy={busy} />
      <LeftOut b={b} edit={edit} busy={busy} />
    </section>
  );
}

function Preview({ v, b, t, shape, film, onTime, ready, lead, from, fresh, onSeen }: {
  v: MadeVideo; b: VideoBoard; t: number; shape: VideoShape; film: React.RefObject<HTMLVideoElement | null>; onTime: (t: number) => void; ready: boolean; lead: number; from: number; fresh: string | null; onSeen: () => void;
}) {
  useEffect(() => {
    let id = 0;
    const tick = () => {
      if (film.current && !film.current.paused) onTime(film.current.currentTime - lead);
      id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, [film, onTime, lead]);
  const box = `mx-auto overflow-hidden rounded-xl bg-black ${shape === "wide" ? "aspect-video w-full" : "aspect-[9/16] h-[56vh] max-h-[560px] max-w-full"}`;
  const opened = useRef(false);
  if (ready)
    return (
      <div className={box} data-film>
        <video key={v.file + shape} ref={film} controls playsInline preload="metadata" className="h-full w-full" src={api.videoUrl(v.id, shape, false, v.file)}
          onLoadedMetadata={(e) => {
            e.currentTarget.currentTime = opened.current ? Math.max(0, t + lead) : from;
            opened.current = true;
          }} onSeeked={(e) => onTime(e.currentTarget.currentTime - lead)} />
      </div>
    );
  const news = fresh ? b.graphics.find((x) => x.id === fresh && x.files[shape]) : undefined;
  const g = news ?? b.graphics.find((x) => x.a <= t && t < x.b && x.files[shape]);
  const empty = !g && b.graphics.find((x) => screen(x) && !gone(x) && x.a <= t && t < x.b);
  const p = b.film.find((x) => x.a <= t && t < x.b) ?? b.film[t < 0 ? 0 : b.film.length - 1];
  const s = b.subtitles_on ? b.subtitles?.[shape]?.find((x) => x.a <= t && t < x.b) : undefined;
  return (
    <div className={`relative ${box}`} data-testid="still" data-film>
      {g ? <Graphic key={g.id + (news ? "new" : "")} v={v} g={g} shape={shape} at={news ? undefined : t - g.a} onEnd={onSeen} />
        : empty ? <p className="grid h-full place-items-center px-6 text-center text-white/75">{screen(empty)}, {empty.state === "making" ? "being drawn now" : "not drawn yet"}</p>
          : <img alt="" className="h-full w-full object-cover" src={api.videoFrame(v.id, p.clip, Math.round((p.from + Math.max(0, Math.min(t, p.b) - p.a)) * 2) / 2)} />}
      {s && !g && <p className="absolute inset-x-4 bottom-[7%] text-center text-[clamp(15px,1.7vw,24px)] font-semibold [text-shadow:0_1px_6px_#000]">{s.text}</p>}
      {!empty && <p key={news ? "new" : "still"} className={`absolute left-3 top-3 rounded-lg px-2.5 py-1 text-[15px] ${news ? "come bg-sun font-semibold text-ink" : "bg-black/70"}`}>{news ? `${titled(b, news)} is ready` : "Still picture. The film comes at the end."}</p>}
    </div>
  );
}

/** One finished graphic, at one moment of it; without a moment it plays once. */
function Graphic({ v, g, shape, at, onEnd }: { v: MadeVideo; g: BoardGraphic; shape: VideoShape; at?: number; onEnd?: () => void }) {
  const r = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    if (r.current && at !== undefined) r.current.currentTime = at;
  }, [at]);
  return (
    <video ref={r} muted playsInline autoPlay={at === undefined} preload="auto" className="h-full w-full object-contain" src={api.videoGraphic(v.id, g.id, shape, g.files[shape] ?? "")}
      onLoadedMetadata={(e) => at !== undefined && (e.currentTarget.currentTime = at)} onEnded={() => at === undefined && onEnd?.()} onError={() => at === undefined && onEnd?.()} />
  );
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
const HEIGHTS = { graphics: "h-[78px]", talk: "h-[66px]", subs: "h-[42px]", extra: "h-[40px]", voice: "h-[44px]" };

function Tracks({ v, b, t, shape, sel, onGo, onPick, clips, cut, onCut }: {
  v: MadeVideo; b: VideoBoard; t: number; shape: VideoShape; sel: Pick; onGo: (t: number) => void; onPick: (s: Pick, at: number) => void; clips: ShelfItem[]; cut: boolean; onCut: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState(0);
  const [zoom, setZoom] = useState(1);
  const drag = useRef(false);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    setRoom(el.clientWidth);
    const o = new ResizeObserver(([e]) => setRoom(e.contentRect.width));
    o.observe(el);
    return () => o.disconnect();
  }, []);
  const { first, last, from, to } = span(b, shape);
  const px = Math.max((room || 900) / (to - from), 7) * zoom;
  const X = (s: number) => (s - from) * px; // speech time to place
  const at = (a: number, z: number) => ({ left: X(a), width: Math.max(3, (z - a) * px - 2) });
  const head = X(t);
  useEffect(() => {  // the playhead never leaves the picture
    const x = box.current;
    if (x && (head < x.scrollLeft || head > x.scrollLeft + x.clientWidth - 30)) x.scrollLeft = Math.max(0, head - x.clientWidth / 3);
  }, [head]);
  const said = b.lines.filter((x) => x.keep && x.at !== null).sort((x, y) => x.at! - y.at!);
  const every = [1, 2, 5, 10, 15, 30, 60, 120].find((s) => s * px >= 56) ?? 300;
  const on = (kind: string, id: string) => (sel?.kind === kind && sel.id === id ? "outline-3 outline-white z-10" : "hover:brightness-115");
  const doing = v.progress?.log?.at(-1);
  const total = to - from;

  // Where a line lay in the raw clips, on a strip as wide as this one: from there the kept lines close up.
  const lens = useMemo(() => b.clips.map((n) => clips.find((c) => c.name === n)?.seconds ?? 30), [b.clips, clips]);
  const rawAll = lens.reduce((a, c) => a + c, 0) || 1;
  const raw = (x: BoardLine) => ((lens.slice(0, x.clip).reduce((a, c) => a + c, 0) + x.from) / rawAll) * total * px;
  const rows = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!cut || !room) return;
    if (!calm())
      for (const el of rows.current?.querySelectorAll<HTMLElement>("[data-raw]") ?? []) {
        const dx = +el.dataset.raw! - el.offsetLeft;
        if (el.dataset.out) el.animate([{ opacity: 0.9, transform: "none" }, { opacity: 0.9, transform: "none", offset: 0.3 }, { opacity: 0, transform: "translateY(46px)" }], { duration: 900, easing: OUT, fill: "forwards" });
        else el.animate([{ transform: `translateX(${dx}px)` }, { transform: `translateX(${dx}px)`, offset: 0.35 }, { transform: "none" }], { duration: 1300, easing: MOVE });
      }
    const i = window.setTimeout(onCut, calm() ? 0 : 1300);
    return () => window.clearTimeout(i);
  }, [cut, !room]); // eslint-disable-line react-hooks/exhaustive-deps

  const seek = (e: React.PointerEvent<HTMLElement>) => onGo(Math.max(from, Math.min(to - 0.05, from + (e.clientX - e.currentTarget.getBoundingClientRect().left) / px)));
  return (
    <div className="mt-6 max-lg:order-1">
      <div className="mb-2 flex items-center justify-between gap-4">
        <p className="tabular-nums"><b className="font-semibold">{clock(Math.max(0, t - first))}</b> <span className="text-white/75">of {clock(last - first)}</span></p>
        <div className="flex items-center gap-2">
          <button type="button" className={`${small} w-10 !px-0`} aria-label="Show more of the timeline" disabled={zoom <= 1} onClick={() => setZoom(zoom / 2)}>−</button>
          <button type="button" className={`${small} w-10 !px-0`} aria-label="Look closer at the timeline" disabled={zoom >= 8} onClick={() => setZoom(zoom * 2)}>+</button>
        </div>
      </div>
      <div className="flex overflow-hidden rounded-xl bg-black/45">
        <div aria-hidden className="hidden w-[92px] shrink-0 pt-8 text-[14px] text-white/75 sm:block">
          {([["Graphics", HEIGHTS.graphics], ["You", HEIGHTS.talk], ["Subtitles", HEIGHTS.subs], ...(b.broll?.length ? [["Extra clips", HEIGHTS.extra]] : []), ["Your voice", HEIGHTS.voice]] as [string, string][]).map(([n, h]) => <p key={n} className={`flex items-center border-t border-white/15 pl-3 ${h}`}>{n}</p>)}
        </div>
        <div ref={box} className="thin min-w-0 flex-1 overflow-x-auto pb-1" data-testid="tracks">
          <div ref={rows} className="relative" style={{ width: total * px }}>
            <div className="relative h-8 cursor-ew-resize touch-none select-none outline-offset-[-3px]" role="slider" tabIndex={0} aria-label="Place in the video" aria-valuemin={0} aria-valuemax={Math.round(last - first)} aria-valuenow={Math.max(0, Math.round(t - first))} aria-valuetext={clock(Math.max(0, t - first))}
              onPointerDown={(e) => (e.button === 0 && ((drag.current = true), e.currentTarget.setPointerCapture(e.pointerId), seek(e)))}
              onPointerMove={(e) => drag.current && seek(e)}
              onPointerUp={() => (drag.current = false)}
              onPointerCancel={() => (drag.current = false)}
              onKeyDown={(e) => {
                const by = { ArrowLeft: -1, ArrowRight: 1, PageUp: -10, PageDown: 10 }[e.key];
                if (by) (e.preventDefault(), onGo(Math.max(from, Math.min(to - 0.05, t + by))));
              }}>
              {Array.from({ length: Math.ceil((last - first) / every) }, (_, i) => <span key={i} className="pointer-events-none absolute top-2 border-l border-white/40 pl-1.5 text-[14px] leading-4 tabular-nums text-white/75" style={{ left: X(first + i * every) }}>{clock(i * every)}</span>)}
            </div>
            <div className={`${ROW} ${HEIGHTS.graphics}`} role="group" aria-label="Graphics">
              {b.graphics.map((g) => {
                const name = screen(g);
                const has = !!g.files[shape] && !gone(g);
                return (
                  <button key={g.id} type="button" data-testid="block-graphic" title={g.see || g.text} aria-label={`${titled(b, g)}: ${gone(g) ? "removed" : g.see || g.text}`} onClick={() => onPick({ kind: "graphic", id: g.id }, g.a + (g.b - g.a) * 0.7)} style={at(g.a, g.b)}
                    className={`absolute inset-y-1.5 overflow-hidden rounded-md text-left text-[14px] leading-tight ${on("graphic", g.id)} ${gone(g) ? "border-2 border-dashed border-white/40 text-white/75" : g.state === "done" ? "bg-sun text-ink" : g.state === "making" ? "text-white" : "border-2 border-dashed border-sun/60 text-white/90"}`}>
                    {g.state === "making" && !gone(g) && <span aria-hidden className="alive absolute inset-0 rounded-md bg-sun/45" />}
                    {has ? <Still url={`${api.videoGraphic(v.id, g.id, shape, g.files[shape]!)}&still=true`} />
                      : <span className="relative block p-1.5">{gone(g) ? (name ? `${name}, removed` : "Removed") : g.state === "making" ? (name ?? doing?.what ?? "Being made") : g.state === "empty" ? (name ? "Left out" : "You are seen") : name ?? "Waiting"}</span>}
                    {has && name && <span className="absolute inset-x-0 bottom-0 overflow-hidden bg-black/80 px-1 py-0.5 text-[13px] text-white">{name}</span>}
                  </button>
                );
              })}
            </div>
            <div className={`${ROW} ${HEIGHTS.talk}`} role="group" aria-label="You talking">
              {cut && b.lines.filter((x) => !x.keep || x.at === null).map((x) => <span key={x.id} aria-hidden data-raw={raw(x)} data-out="1" className="absolute inset-y-1.5 w-7 rounded-md bg-now" style={{ left: raw(x) }} />)}
              {said.map((x, i) => {
                const end = said[i + 1]?.at ?? b.seconds;
                return (
                  <button key={x.id} type="button" data-testid="block-line" data-raw={cut ? raw(x) : undefined} title={x.text} onClick={() => onPick({ kind: "line", id: x.id }, x.at! + 0.05)} style={at(x.at!, end)}
                    className={`absolute inset-y-1.5 overflow-hidden rounded-md bg-raised text-left text-[14px] leading-tight ${on("line", x.id)} ${x.wanted ? "" : "opacity-30"}`}>
                    <Still url={(end - x.at!) * px >= 40 ? api.videoFrame(v.id, x.clip, Math.round((x.from + 0.5) * 2) / 2) : ""} />
                    <span className="absolute inset-x-0 bottom-0 truncate bg-black/65 px-1.5 py-0.5">{x.text}</span>
                  </button>
                );
              })}
            </div>
            <div className={`${ROW} ${HEIGHTS.subs} ${b.subtitles_on ? "" : "opacity-35"}`} role="group" aria-label="Subtitles">
              {b.subtitles?.[shape]?.map((s, i) => (
                <button key={`${s.a}`} type="button" data-testid="block-sub" title={s.text} onClick={() => onPick({ kind: "sub", id: String(i) }, s.a + 0.05)} style={at(s.a, s.b)}
                  className={`absolute inset-y-1.5 truncate rounded-md bg-white/20 px-1.5 text-left text-[14px] hover:bg-white/35 ${on("sub", String(i))}`}>{s.text}</button>
              ))}
            </div>
            {!!b.broll?.length && (
              <div className={`${ROW} ${HEIGHTS.extra}`} role="group" aria-label="Extra clips">
                {b.broll.map((x) => <span key={x.a} title={x.name} style={at(x.a, x.b)} className="absolute inset-y-1.5 truncate rounded-md bg-mint px-1.5 text-[14px] leading-7 text-ink">{x.name}</span>)}
              </div>
            )}
            <Wave b={b} px={px} left={X(0)} />
            <span aria-hidden className="pointer-events-none absolute inset-y-0 left-0 z-20 w-0.5 bg-now" style={{ transform: `translateX(${head}px)` }}>
              <span className="absolute -left-[5px] top-0 h-3 w-3 rounded-full bg-now" />
            </span>
          </div>
        </div>
      </div>
      <p className="mt-2 text-white/75">Click anything in it to change it.<span className="sm:hidden"> From top to bottom: graphics, you, subtitles{b.broll?.length ? ", extra clips" : ""}, your voice.</span></p>
    </div>
  );
}

function Wave({ b, px, left }: { b: VideoBoard; px: number; left: number }) {
  const w = b.seconds * px;
  const d = useMemo(() => b.wave.map((x, i) => `M${((i + 0.5) / b.wave.length) * w} ${20 - x * 0.18}V${20 + x * 0.18}`).join(""), [b.wave, w]);
  return <div className={`${ROW} ${HEIGHTS.voice}`}><svg className="absolute top-0 block h-10" style={{ left }} width={w} height={40} role="img" aria-label="Your voice"><path d={d} stroke="var(--color-mint)" strokeWidth={Math.max(1, px / 10 - 1)} /></svg></div>;
}

function Inspector({ v, b, sel, shape, edit, busy, close }: { v: MadeVideo; b: VideoBoard; sel: NonNullable<Pick>; shape: VideoShape; edit: (op: EditOp) => Promise<boolean>; busy: boolean; close: () => void }) {
  const g = sel.kind === "graphic" ? b.graphics.find((x) => x.id === sel.id) : undefined;
  const line = sel.kind === "line" ? b.lines.find((x) => x.id === sel.id) : undefined;
  const s = sel.kind === "sub" ? b.subtitles?.[shape]?.[+sel.id] : undefined;
  return (
    <div className="come min-w-0 rounded-xl bg-white/10 p-5 [overflow-wrap:anywhere] lg:min-h-full" data-testid="inspector">
      <button type="button" className="quiet mb-3 text-white/75 hover:text-white" onClick={close}>Back</button>
      {g ? <OfGraphic v={v} g={g} name={titled(b, g)} shape={shape} edit={edit} busy={busy} />
        : line ? <OfLine x={line} b={b} edit={edit} busy={busy} />
          : s ? <OfSubtitle key={s.text} text={s.text} on={b.subtitles_on} save={(text) => edit({ do: "words", ids: s.ids, text })} turn={() => edit({ do: "subtitles", on: !b.subtitles_on })} busy={busy} />
            : <p className="text-white/75">This is not in the video any more.</p>}
    </div>
  );
}

function OfGraphic({ v, g, name, shape, edit, busy }: { v: MadeVideo; g: BoardGraphic; name: string; shape: VideoShape; edit: (op: EditOp) => Promise<boolean>; busy: boolean }) {
  const [wish, setWish] = useState("");
  const [words, setWords] = useState<Record<string, string>>({});
  const out = gone(g);
  const copied = g.place === "reel";
  const changed = Object.entries(words).some(([k, x]) => x !== g.words[k]);
  return (
    <>
      <div className="flex items-baseline justify-between gap-4">
        <h4 className="title">{name}</h4>
        <button type="button" className="quiet shrink-0" disabled={busy} onClick={() => edit({ do: "graphic_gone", id: g.id, gone: !out })}>{out ? "Bring it back" : "Remove"}</button>
      </div>
      {screen(g) ? g.text && <p className="mt-1.5 text-white/75">It says: “{g.text}”</p> : <p className="mt-1.5 text-white/75">{copied ? `In the reel: ${g.see || g.text}` : `While you say: “${g.text}”`}</p>}
      {g.note && <p className="mt-2 font-semibold">{g.note}</p>}
      {!out && (
        <>
          {copied && <p className="mt-3 text-white/75">Copied from the reel: same place, colours and movement.</p>}
          {!copied && <form className="mt-4" onSubmit={async (e) => (e.preventDefault(), (await edit({ do: "graphic_ask", id: g.id, text: wish })) && setWish(""))}>
            <label className="font-semibold" htmlFor="wish">Say what to change</label>
            <textarea id="wish" rows={2} className={`${field} mt-1.5`} value={wish} placeholder={screen(g) ? "Make the title bigger and the background dark" : "Show a laptop instead of a phone"} onChange={(e) => setWish(e.target.value)} />
            <div className="mt-2 flex flex-wrap gap-3">
              <button type="submit" className={small} disabled={busy || !wish.trim()}>Change it</button>
              <button type="button" className={small} disabled={busy} onClick={() => edit({ do: "graphic_new", id: g.id })}>Try another idea</button>
            </div>
          </form>}
          {!!g.asked?.length && <p className="mt-3 text-white/75">You asked for: {g.asked.map((x) => `“${x}”`).join(", ")}</p>}
          {Object.keys(g.words).length > 0 && (
            <details className="fold mt-4" open={copied || undefined}>
              <summary className="font-semibold">Change the words in it</summary>
              <form className="mt-2 grid gap-2" onSubmit={async (e) => (e.preventDefault(), (await edit({ do: "graphic_words", id: g.id, words: { ...g.words, ...words } })) && setWords({}))}>
                {Object.entries(g.words).map(([k, x]) => <input key={k} aria-label={k === "title" ? "Headline" : `Words: ${x}`} maxLength={64} className={field} value={words[k] ?? x} onChange={(e) => setWords({ ...words, [k]: e.target.value })} />)}
                {!copied && <p className="text-white/75">Stars around a word give it your colour: *word*</p>}
                <button type="submit" className={`${small} justify-self-start`} disabled={busy || !changed}>Save the words</button>
              </form>
            </details>
          )}
          {g.files[shape] && (
            <details className="fold mt-3">
              <summary>Watch it alone</summary>
              <video key={g.files[shape]} controls muted preload="none" className="mt-2 max-h-[220px] w-full rounded-lg bg-black" src={api.videoGraphic(v.id, g.id, shape, g.files[shape]!)} />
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
        <button type="button" className="quiet shrink-0" disabled={busy} onClick={() => edit({ do: "line", id: x.id, keep: !x.wanted })}>{x.wanted ? "Cut it out" : "Keep it"}</button>
      </div>
      <p className="mt-2">“{x.text}”</p>
      <p className="mt-2 text-white/75">From {b.clips[x.clip]}, at {clock(x.from)}</p>
      <form className="mt-4" onSubmit={async (e) => (e.preventDefault(), (await edit({ do: "add", line: x.id, text: wish })) && setWish(""))}>
        <label className="font-semibold" htmlFor="add">Add a graphic here</label>
        <textarea id="add" rows={2} className={`${field} mt-1.5`} value={wish} placeholder="What should it show? Leave this empty to let the AI decide." onChange={(e) => setWish(e.target.value)} />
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
        <button type="button" className="quiet shrink-0" disabled={busy} onClick={turn}>{on ? "Turn all subtitles off" : "Turn subtitles on"}</button>
      </div>
      <input id="sub" className={`${field} mt-3`} value={x} onChange={(e) => setX(e.target.value)} />
      <button type="submit" className={`${small} mt-3`} disabled={busy || x.trim() === text}>Save</button>
    </form>
  );
}

function Ask({ v, b, text, setText, ask, busy, working }: { v: MadeVideo; b: VideoBoard; text: string; setText: (x: string) => void; ask: () => void; busy: boolean; working: boolean }) {
  const last = b.requests.slice(-5).reverse();
  return (
    <form className="min-w-0" data-testid="ask" onSubmit={(e) => (e.preventDefault(), ask())}>
      <label htmlFor={`ask-${v.id}`} className="title">Ask for any change</label>
      <p className="mt-1 text-white/75">In English or Hindi. Lines, graphics, text, subtitles, zooms, light, music and how loud it is.</p>
      <textarea id={`ask-${v.id}`} rows={3} className={`${field} mt-3 block text-[17px]`} value={text} maxLength={600} placeholder="No subtitles, make the text bigger and my voice louder" onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && (e.preventDefault(), text.trim() && !busy && ask())} />
      <button type="submit" className="go press mt-2" disabled={busy || !text.trim()}>{busy ? "Sending…" : "Ask the AI"}</button>
      {v.state === "waiting" ? <p className="mt-2 text-white/75">Your request is kept. It starts when the other work is done.</p> : working && <p className="mt-2 text-white/75">It reads your request when the graphic it is making is done.</p>}
      {last.length > 0 && (
        <ul className="mt-4 space-y-2" data-testid="requests">
          {last.map((r) => (
            <li key={r.id} className="border-t border-white/15 pt-2 [overflow-wrap:anywhere]">
              “{r.text}”
              <span className="block text-white/75">{r.state === "waiting" ? "Waiting to be read" : r.answer}</span>
            </li>
          ))}
        </ul>
      )}
    </form>
  );
}

function Writing({ b, edit, busy }: { b: VideoBoard; edit: (op: EditOp) => Promise<boolean>; busy: boolean }) {
  const [more, setMore] = useState("");
  if (!b.texts) return null;
  return (
    <details className="fold mt-6 max-lg:order-3" data-testid="writing">
      <summary className="font-semibold">Text on the picture{b.texts.length > 0 && ` (${b.texts.length})`}</summary>
      <ul className="mt-2">
        {b.texts.map((x, i) => (
          <li key={x.id} className="flex items-start justify-between gap-5 border-t border-white/15 py-3">
            <textarea aria-label={`Text ${i + 1}`} rows={Math.min(6, x.t.split("\n").length)} className={`${field} min-w-0 max-w-[60ch] flex-1`} defaultValue={x.t} key={x.t} disabled={busy} maxLength={400}
              onBlur={(e) => e.target.value.trim() && e.target.value.trim() !== x.t && edit({ do: "text", act: "change_text", number: i + 1, to: e.target.value.trim() })} />
            <button type="button" className="quiet shrink-0" disabled={busy} onClick={() => edit({ do: "text", act: "remove_text", number: i + 1 })}>Take it away</button>
          </li>
        ))}
      </ul>
      <form className="flex flex-wrap items-center gap-3 border-t border-white/15 pt-3" onSubmit={async (e) => (e.preventDefault(), more.trim() && (await edit({ do: "text", act: "add_text", text: more.trim(), place: "" })) && setMore(""))}>
        <input aria-label="New text" className={`${field} min-w-0 max-w-[60ch] flex-1`} value={more} maxLength={200} placeholder="New text" onChange={(e) => setMore(e.target.value)} />
        <button type="submit" className={small} disabled={busy || !more.trim()}>Add it</button>
      </form>
    </details>
  );
}

function LeftOut({ b, edit, busy }: { b: VideoBoard; edit: (op: EditOp) => Promise<boolean>; busy: boolean }) {
  const L = b.lines.filter((x) => !x.keep || !x.wanted);
  if (!L.length) return null;
  return (
    <details className="fold mt-6 max-lg:order-3" data-testid="left-out">
      <summary className="font-semibold">{L.length === 1 ? "1 line was" : `${L.length} lines were`} left out</summary>
      <ul className="mt-2">
        {L.map((x) => (
          <li key={x.id} className="flex items-baseline justify-between gap-5 border-t border-white/15 py-2">
            <span className="min-w-0 [overflow-wrap:anywhere]">“{x.text}”<span className="block text-white/75">{x.why ? x.why.charAt(0).toUpperCase() + x.why.slice(1) : "You took it out"}</span></span>
            <button type="button" className="quiet shrink-0" disabled={busy} onClick={() => edit({ do: "line", id: x.id, keep: !x.wanted })}>{x.wanted ? "Leave it out" : "Bring it back"}</button>
          </li>
        ))}
      </ul>
    </details>
  );
}
