import { useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { api, netError, type ApiErrorBody, type Director, type MadeVideo, type Shelf } from "./api";
import Guard from "./components/Guard";
import Problem from "./components/Problem";
import Top from "./components/Top";
import { hasFiles } from "./editor/bits";
import BrandRoom from "./editor/BrandRoom";
import Creators from "./editor/Creators";
import TheAI from "./editor/TheAI";
import MakeVideo, { firstChoice, keepChoice, type Choice } from "./editor/MakeVideo";
import { morph } from "./editor/motion";
import Rack from "./editor/Rack";
import Watch from "./editor/Watch";
import Working from "./editor/Working";

const AREAS = [
  ["videos", "My videos"],
  ["reels", "Reels"],
  ["creators", "Creators"],
  ["brand", "My brand"],
  ["ai", "The AI"],
] as const;
type Area = (typeof AREAS)[number][0];
const areaOf = (): Area => AREAS.find(([k]) => k === window.location.hash.split("/")[2])?.[0] ?? "videos";
const making = (d: Director | null) => d?.videos.find((v) => v.state === "working" || v.state === "waiting");

/** Raw clips in, an edited video out. One stage; the rack beside it says what stands on it. */
export default function ReelEditor() {
  const [d, setD] = useState<Director | null>(null);
  const [err, setErr] = useState<ApiErrorBody | null>(null); // something you did
  const [lost, setLost] = useState<ApiErrorBody | null>(null); // the page could not be read; goes away by itself
  const [adding, setAdding] = useState<{ to: Shelf; text: string } | null>(null);
  const [area, setArea] = useState<Area>(areaOf);
  const [on, setOn] = useState<string>("new");
  const [fresh, setFresh] = useState<string[]>([]);
  const [choice, setChoice] = useState<Choice>(firstChoice);
  const [picture, setPicture] = useState<string | undefined>(); // what the pressed tile showed, until the film is there
  const was = useRef<Director | null>(null);
  const looking = useRef("new");
  looking.current = on;

  const load = useCallback(
    () =>
      api
        .director()
        .then((x) => {
          const old = was.current;
          was.current = x;
          setLost(null);
          const a = making(old);
          const b = making(x);
          if (!old) {
            setD(x);
            const v = x.videos[0];
            setOn((b ?? (v?.state === "failed" ? v : (x.videos.find((q) => q.files.length) ?? v)))?.id ?? "new");
          } else if (b && b.id !== a?.id) {
            morph(() => (setD(x), setOn(b.id), window.scrollTo(0, 0))); // it began: the stage goes to it
          } else if (a && !b) {
            const v = x.videos.find((q) => q.id === a.id);
            const done = v?.state === "done" && v.files.length > 0;
            morph(() => {
              setD(x);
              if (done) setFresh((L) => [...L, a.id]);
              if (looking.current === a.id) window.scrollTo(0, 0);
            });
          } else if (looking.current !== "new" && !x.videos.some((v) => v.id === looking.current)) {
            morph(() => (setD(x), setOn(x.videos[0]?.id ?? "new")));
          } else setD(x);
        })
        .catch((e) => setLost(netError(e))),
    [],
  );
  const now = making(d);
  const waiting = !!d && (!!now || [...d.clips, ...d.creators, ...d.reels].some((x) => !x.ready) || d.links.some((l) => l.state === "waiting" || l.state === "getting"));
  const training = !!d?.learning?.working;
  useEffect(() => {
    load();
    const t = window.setInterval(load, waiting ? 1200 : training ? 2500 : 6000);
    return () => window.clearInterval(t);
  }, [load, waiting, training]);

  useEffect(() => {
    const go = () => {
      const next = areaOf();
      setArea((old) => {
        if (old === next) return old;
        const at = (a: Area) => AREAS.findIndex(([k]) => k === a);
        const right = at(next) > at(old);
        queueMicrotask(() => morph(() => setArea(next), null, right ? "right" : "left"));
        return old;
      });
    };
    window.addEventListener("hashchange", go);
    return () => window.removeEventListener("hashchange", go);
  }, []);

  // how far it is, readable while you do something else
  const far = now ? Math.floor(now.done * 100) : null;
  useEffect(() => {
    if (far === null) return;
    const title = document.title;
    document.title = `${far}% Making your video`;
    return () => {
      document.title = title;
    };
  }, [far]);

  const act = (p: Promise<unknown>) => (setErr(null), p.then(load).catch((e) => setErr(netError(e))));

  async function add(to: Shelf, files: File[]) {
    setErr(null);
    for (const [k, f] of files.entries()) {
      setAdding({ to, text: files.length > 1 ? `Adding ${k + 1} of ${files.length}…` : "Adding it…" });
      const fd = new FormData();
      fd.append("files", f);
      try {
        await api.directorAdd(to, fd);
      } catch (e) {
        setErr(netError(e));
      }
      await load();
    }
    setAdding(null);
  }
  async function choose(to: Shelf) {
    setAdding({ to, text: "Choose them in the window that opened" });
    await act(api.directorChoose(to));
    setAdding(null);
  }
  const busy = (to: Shelf) => (adding?.to === to ? adding.text : null);
  const pick = (id: string, from: HTMLElement | null) => {
    window.scrollTo({ top: 0 });
    if (id === on) return;
    setPicture(from?.querySelector("img")?.src);
    morph(() => setOn(id), from);
  };
  // "Your video is ready" is said once: when you go on to something else, it is an ordinary video
  useEffect(() => () => setFresh((L) => (L.includes(on) ? L.filter((x) => x !== on) : L)), [on]);

  const v: MadeVideo | undefined = d?.videos.find((x) => x.id === on);
  return (
    <div className="room min-h-full" onDragOver={(e) => e.preventDefault()} onDrop={(e) => e.preventDefault()}
      onDragEnter={(e) => hasFiles(e) && area === "videos" && d && on !== "new" && pick("new", null)}>
      <Top tone="light" at="editor" />
      <Problem error={err ?? lost} onClose={err ? () => setErr(null) : undefined} />
      <main className="overflow-x-clip px-5 pb-16 pt-3 lg:px-10">
        <h1 className="sr-only">Reel Editor</h1>
        <div className="flex flex-wrap items-end justify-between gap-x-10 gap-y-2">
          <Areas on={area} />
          {d && <State d={d} now={now} show={() => now && (area === "videos" ? pick(now.id, null) : (setOn(now.id), (window.location.hash = "#/editor")))} />}
        </div>
        <div className="area mt-5">
          {!d ? (
            <Opening failed={!!lost} />
          ) : area === "creators" || area === "reels" ? (
            <Creators key={area} to={area} d={d} busy={busy(area)} onAdd={(f) => add(area, f)} onChoose={() => choose(area)} act={act} />
          ) : area === "brand" ? (
            <BrandRoom brand={d.brand} onError={setErr} onSaved={(b) => setD((x) => x && { ...x, brand: b })} />
          ) : area === "ai" ? (
            <TheAI d={d} act={act} />
          ) : (
            <div className={d.videos.length ? "grid grid-cols-[minmax(0,1fr)] items-start gap-x-6 gap-y-4 lg:grid-cols-[172px_minmax(0,1fr)] xl:grid-cols-[204px_minmax(0,1fr)]" : ""}>
              {d.videos.length > 0 && <Rack videos={d.videos} on={v ? on : "new"} fresh={fresh.filter((x) => x !== on)} pick={pick} />}
              <div className="on-ink min-w-0 rounded-[26px] bg-ink text-white">
                {!v ? (
                  <MakeVideo d={d} act={act} busy={busy("clips")} onAdd={(f) => add("clips", f)} onChoose={() => choose("clips")} choice={choice} setChoice={(c) => (keepChoice(c), setChoice(c))} making={now?.name ?? null} />
                ) : v === now ? (
                  <Guard key={`${v.id}w`} what="The progress"><Working v={v} act={act} clips={d.clips} /></Guard>
                ) : (
                  <Guard key={v.id} what="This video"><Watch v={v} act={act} clips={d.clips} busy={!!now} fresh={fresh.includes(v.id)} start={picture} /></Guard>
                )}
              </div>
            </div>
          )}
        </div>
      </main>
    </div>
  );
}

/** What the laptop does for you at this moment. */
function State({ d, now, show }: { d: Director; now: MadeVideo | undefined; show: () => void }) {
  const l = d.learning;
  if (now) return <button type="button" className="quiet py-1.5 tabular-nums" onClick={show}>Making “{now.name}”, {Math.floor(now.done * 100)}%</button>;
  return <a href="#/editor/ai" className="py-1.5 text-soft underline-offset-4 hover:underline">{d.outside?.length ? `Running in the background: ${d.outside[0]}` : l?.working ? "Ready. It practises until you start a video." : "Ready. Nothing is running."}</a>;
}

/** The five parts of this page, as its headline. The line slides under the one you are in. */
function Areas({ on }: { on: Area }) {
  const box = useRef<HTMLElement>(null);
  const [at, setAt] = useState<{ x: number; y: number; w: number; h: number } | null>(null);
  useEffect(() => {
    const see = () => {
      const a = box.current?.querySelector<HTMLElement>("[aria-current]");
      if (a) flushSync(() => setAt({ x: a.offsetLeft, y: a.offsetTop, w: a.offsetWidth, h: a.offsetHeight }));
    };
    const id = requestAnimationFrame(see);
    const o = new ResizeObserver(() => requestAnimationFrame(see));
    // the words get their final width only when the letters are loaded
    for (const x of [box.current, ...(box.current?.children ?? [])]) if (x instanceof HTMLAnchorElement || x === box.current) x && o.observe(x);
    return () => {
      cancelAnimationFrame(id);
      o.disconnect();
    };
  }, [on]);
  return (
    <nav ref={box} aria-label="Reel Editor" className="relative flex flex-wrap gap-x-3 gap-y-1 sm:gap-x-7">
      {at && <span aria-hidden className="absolute left-0 top-0 h-1 rounded-full bg-ink transition-[transform,width] duration-250 ease-(--ease-out-strong)" style={{ width: at.w, transform: `translate(${at.x}px, ${at.y + at.h - 4}px)` }} />}
      {AREAS.map(([k, name]) => (
        <a key={k} href={k === "videos" ? "#/editor" : `#/editor/${k}`} aria-current={k === on ? "page" : undefined} className={`display relative pb-3 pt-1 text-[clamp(20px,2.3vw,32px)] transition-colors ${k === on ? "" : "text-ink/55 hover:text-ink"}`}>
          {name}
        </a>
      ))}
    </nav>
  );
}

function Opening({ failed }: { failed: boolean }) {
  return (
    <div className="grid min-h-[60vh] place-items-center rounded-[26px] bg-ink p-8 text-center text-white">
      <p className="display text-[30px]" role="status">{failed ? "Your videos could not be opened. Trying again every few seconds." : "Opening your videos…"}</p>
    </div>
  );
}
