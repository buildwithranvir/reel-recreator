import { useCallback, useEffect, useRef, useState } from "react";
import { api, netError, type ApiErrorBody, type Director, type MadeVideo, type Shelf } from "./api";
import Guard from "./components/Guard";
import Problem from "./components/Problem";
import Shell from "./components/Shell";
import { hasFiles } from "./editor/bits";
import BrandRoom from "./editor/BrandRoom";
import Creators from "./editor/Creators";
import TheAI from "./editor/TheAI";
import MakeVideo, { firstChoice, keepChoice, type Choice } from "./editor/MakeVideo";
import { morph } from "./editor/motion";
import Rack from "./editor/Rack";
import Watch from "./editor/Watch";
import Working from "./editor/Working";
import { steadily } from "./steady";

const AREAS = {
  videos: ["My reels", ""],
  reels: ["Learns from", "Paste reels you love. It studies them by itself, and you can have any of them made again with you in it."],
  creators: ["Learns from", "Add YouTube videos whose editing you love. Gemma trains on them, and your wide videos follow their style."],
  brand: ["My brand", "Set this once. Every video uses it, and it saves by itself."],
  ai: ["Training", "It learns from the reels and videos you add, on this laptop and for free. It stops by itself."],
} as const;
type Area = keyof typeof AREAS;
const areaOf = (): Area => {
  const k = window.location.hash.split("/")[2];
  return k && Object.hasOwn(AREAS, k) ? (k as Area) : "videos";
};
const making = (d: Director | null) => d?.videos.find((v) => v.state === "working" || v.state === "waiting");

/** Raw clips in, an edited video out. One stage; the rack beside it says what stands on it. */
export default function ReelEditor() {
  const [d, setD] = useState<Director | null>(null);
  const [err, setErr] = useState<ApiErrorBody | null>(null); // something you did
  const [told, setTold] = useState(""); // something that went well and is worth a line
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
    return steadily(load, waiting ? 1200 : training ? 2500 : 6000);
  }, [load, waiting, training]);

  useEffect(() => {
    const go = () => {
      const next = areaOf();
      setArea((old) => {
        if (old === next) return old;
        queueMicrotask(() => morph(() => setArea(next), null, "right"));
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

  // a reel that was just added is the one you mean, until you choose another or none
  const known = useRef<Set<string> | null>(null);
  useEffect(() => {
    if (!d) return;
    const L = d.reels.filter((r) => !r.done);
    const fresh_ = known.current ? L.filter((r) => !known.current!.has(r.id)) : choice.like === undefined ? L : [];
    known.current = new Set(L.map((r) => r.id));
    const r = fresh_.filter((q) => !q.missing && !q.problem).at(-1);
    if (r) setChoice((c) => ({ ...c, like: r.id }));
  }, [d, choice.like]);

  const act = (p: Promise<unknown>) => (setErr(null), setTold(""), p.then(load).catch((e) => setErr(netError(e))));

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
    <Shell at={area} title={AREAS[area][0]} about={AREAS[area][1]} onDragOver={(e) => e.preventDefault()} onDrop={(e) => e.preventDefault()}
      onDragEnter={(e) => hasFiles(e) && area === "videos" && d && on !== "new" && pick("new", null)}>
      <Problem error={err ?? lost} onClose={err ? () => setErr(null) : undefined} />
      <p role="status" data-testid="told" className={told ? "mb-4 rounded-2xl bg-mint px-5 py-3 font-semibold text-ink [overflow-wrap:anywhere]" : "sr-only"}>{told}</p>
          {!d ? (
            <Opening failed={!!lost} />
          ) : area === "creators" || area === "reels" ? (
            <Creators key={area} to={area} d={d} busy={busy(area)} onAdd={(f) => add(area, f)} onChoose={() => choose(area)} act={act} />
          ) : area === "brand" ? (
            <BrandRoom brand={d.brand} onError={setErr} onSaved={(b) => setD((x) => x && { ...x, brand: b })} />
          ) : area === "ai" ? (
            <TheAI d={d} act={act} />
          ) : (
            <div className={d.videos.length ? "grid grid-cols-[minmax(0,1fr)] items-start gap-x-6 gap-y-4 xl:grid-cols-[164px_minmax(0,1fr)] 2xl:grid-cols-[204px_minmax(0,1fr)]" : ""}>
              {d.videos.length > 0 && <Rack videos={d.videos} on={v ? on : "new"} fresh={fresh.filter((x) => x !== on)} pick={pick} />}
              <div className="on-ink min-w-0 rounded-[26px] bg-ink text-white">
                {!v ? (
                  <MakeVideo d={d} act={act} busy={busy("clips")} onAdd={(f) => add("clips", f)} onChoose={() => choose("clips")} reelBusy={busy("reels")} onReel={() => choose("reels")} choice={choice} setChoice={(c) => (keepChoice(c), setChoice(c))} making={now?.name ?? null} />
                ) : v === now ? (
                  <Guard key={`${v.id}w`} what="The progress"><Working v={v} act={act} clips={d.clips} /></Guard>
                ) : (
                  <Guard key={v.id} what="This video"><Watch v={v} all={d.videos} pick={(id) => pick(id, null)} act={act} clips={d.clips} busy={!!now} fresh={fresh.includes(v.id)} start={picture} tell={(t) => (setTold(t), window.scrollTo(0, 0))} /></Guard>
                )}
              </div>
            </div>
          )}
    </Shell>
  );
}

function Opening({ failed }: { failed: boolean }) {
  return (
    <div className="grid min-h-[60vh] place-items-center rounded-[26px] bg-ink p-8 text-center text-white">
      <p className="display text-[30px]" role="status">{failed ? "Your videos could not be opened. Trying again every few seconds." : "Opening your videos…"}</p>
    </div>
  );
}
