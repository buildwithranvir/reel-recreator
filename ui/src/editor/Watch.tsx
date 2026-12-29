import { useRef, useState } from "react";
import { api, type MadeVideo, type ShelfItem, type VideoBoard, type VideoShape } from "../api";
import { big, clock, SHAPES, Switch, useShot, type Act } from "./bits";
import Board, { whole } from "./Board";
import { morph } from "./motion";
import Done from "./Done";
import Post from "./Post";
import Versions from "./Versions";

/** One video on the stage: watch it, save it, change it. */
export default function Watch({ v, all, pick, act, clips, busy, fresh, start, tell }: { v: MadeVideo; all: MadeVideo[]; pick: (id: string) => void; act: Act; clips: ShelfItem[]; busy: boolean; fresh: boolean; start?: string; tell: (t: string) => void }) {
  const [shape, setShape] = useState<VideoShape>(v.files[0] ?? "wide");
  const [board, setBoard] = useState<VideoBoard | null>(null);
  const [none, setNone] = useState(false);
  const [handing, setHanding] = useState<"desktop" | "capcut" | null>(null);
  const [handed, setHanded] = useState("");
  const [naming, setNaming] = useState<string | null>(null);
  const [again, setAgain] = useState(0); // the players are put back when a project could not be ended
  const at = useRef(0);
  const film = useRef<HTMLVideoElement>(null);
  const other = useRef<HTMLVideoElement>(null); // the reel it was made after, playing along without its sound
  const [arrived] = useState(fresh); // it opens like a shutter only the first time it is seen
  const show = v.files.includes(shape) ? shape : v.files[0];
  const poster = useShot(v, show);

  async function change() {
    film.current?.pause();
    at.current = film.current?.currentTime ?? 0;
    const b = await api.videoBoard(v.id).then(whole).catch(() => null);
    if (b) morph(() => setBoard(b));
    else setNone(true);
  }
  function hand(to: "desktop" | "capcut") {
    if (!show) return;
    setHanding(to);
    setHanded("");
    act((to === "desktop" ? api.videoDesktop(v.id, show) : api.videoCapcut(v.id, show))
      .then((r) => setHanded(to === "desktop" ? `“${r.name}” is on your desktop.` : `CapCut is starting, which can take half a minute. Then open “${r.name}” there, the first project in the list.`))
      .finally(() => setHanding(null)));
  }
  const remove = <button type="button" className="quiet text-white/75 hover:text-white" onClick={() => confirm("Delete this video? Your clips stay.") && act(api.videoRemove(v.id))}>Delete</button>;

  /** The computer cannot delete a film that is still open in a player. */
  function letGo() {
    for (const p of [film.current, other.current]) {
      p?.pause();
      p?.removeAttribute("src");
      p?.load();
    }
  }
  const running = busy || all.some((x) => x.state === "working" || x.state === "waiting");
  const done = <Done v={v} act={act} busy={running || !!handing} letGo={letGo} back={() => setAgain((n) => n + 1)} tell={tell} />;

  if (!show)
    return (
      <div className="p-5 lg:p-8" data-testid="made-video">
        <h2 className={`display [overflow-wrap:anywhere] ${big(v.name, "text-[clamp(28px,3.2vw,44px)]")}`}>{v.state === "failed" ? `“${v.name}” could not be finished` : `“${v.name}” was stopped`}</h2>
        <p className="mt-3 max-w-[70ch] text-[17px] [overflow-wrap:anywhere]">{v.state === "failed" ? v.error : `Stopped at ${Math.round(v.done * 100)}%. What is finished was kept, so it goes on from there.`}</p>
        <div className="mt-6 flex flex-wrap items-center gap-x-6 gap-y-3">
          <button type="button" className="go press" disabled={busy} onClick={() => act(api.videoDo(v.id, "start"))}>Continue</button>
          {done}
          {remove}
          {busy && <span className="text-white/75">Another video is being made. This one can go on after it.</span>}
        </div>
        {!busy && <div className="mt-9"><Board v={v} act={act} clips={clips} /></div>}
      </div>
    );
  if (board && !busy)
    return (
      <div className="p-5 lg:p-6" data-testid="made-video">
        <Board v={v} act={act} clips={clips} first={board} from={at.current} close={(t) => ((at.current = t), morph(() => setBoard(null)))} />
      </div>
    );

  const tall = show === "tall";
  const has = [v.start && "Start screen", v.end && "End screen", v.beat && "Beat", v.broll && `${v.broll} extra clip${v.broll > 1 ? "s" : ""}`].filter(Boolean).join(", ");
  const like = v.like?.there ? v.like : null;
  const S = Object.values(v.copied?.same ?? {});
  const along = (e: React.SyntheticEvent<HTMLVideoElement>) => {
    const [a, b] = [e.currentTarget, other.current];
    if (!b) return;
    const t = b.duration && v.seconds ? Math.min(b.duration, (a.currentTime / v.seconds) * b.duration) : a.currentTime;
    if (Math.abs(b.currentTime - t) > 1.2 || a.paused) b.currentTime = t;
    if (a.paused) b.pause();
    else b.play().catch(() => undefined);
  };
  const facts = ([
    ["Graphics like it", S.length ? `${Math.round(S.reduce((x, y) => x + y, 0) / S.length)}%, ${S.length} copied` : ""],
    ["Lines that match", v.copied ? `${v.copied.matched} of ${v.copied.lines}` : ""],
    ["Made after", like ? "" : (v.like?.title ?? "")],
    ["Length", v.seconds ? clock(v.seconds) : ""],
    ["Cut from", v.raw ? clock(v.raw) : ""],
    ["Graphics", String(v.graphics)],
    ["Also in it", has],
    ["Size", tall ? "1080×1920" : "1920×1080"],
  ] as const).filter(([, x]) => x);
  return (
    <div>
    <div className={`p-3 lg:p-4 ${tall && !like ? "grid gap-x-8 md:grid-cols-[auto_minmax(0,1fr)]" : tall ? "gap-x-7 lg:grid lg:grid-cols-[minmax(0,1.9fr)_minmax(250px,1fr)]" : ""}`} data-testid="made-video">
      <div className={like ? `grid items-start justify-center gap-3 lg:gap-4 ${tall ? "grid-cols-[repeat(2,minmax(0,calc((100vh-190px)*0.5625)))]" : "lg:grid-cols-2"}` : "contents"}>
      {like && (
        <figure className="min-w-0" data-testid="original">
          <video key={again} ref={other} muted playsInline preload="metadata" poster={api.directorThumb("reels", like.id)} src={api.reelFilm(like.id)} className={`w-full rounded-[14px] bg-black ${tall ? "aspect-[9/16]" : "aspect-video"}`} />
          <figcaption className="mt-2 text-white/75">The reel</figcaption>
        </figure>
      )}
      <figure className="min-w-0">
      <div data-film className={`overflow-hidden rounded-[14px] bg-black ${arrived ? "reveal" : ""} ${like ? (tall ? "aspect-[9/16] w-full" : "aspect-video w-full") : tall ? "mx-auto aspect-[9/16] h-[min(74vh,720px)] max-w-full" : "mx-auto aspect-video w-[max(280px,min(100%,(100vh-318px)*1.7778))] max-w-full"}`}>
        <video key={`${show}${v.file}${again}`} ref={film} controls playsInline preload="metadata" poster={at.current ? undefined : poster || start || undefined} className="h-full w-full" src={api.videoUrl(v.id, show, false, v.file)}
          onPlay={along} onPause={along} onSeeked={along} onLoadedMetadata={(e) => at.current && (e.currentTarget.currentTime = at.current)} />
      </div>
      {like && <figcaption className="mt-2 text-white/75">Yours</figcaption>}
      </figure>
      </div>
      <div className={`flex gap-x-8 gap-y-6 px-2 pb-2 pt-5 lg:px-3 ${tall ? "flex-col justify-center" : "flex-wrap items-start justify-between"}`}>
        <div className={`min-w-0 ${tall ? "" : "flex-1 basis-[300px]"}`}>
          {arrived && <p className="mb-1 font-semibold text-mint" role="status">Your video is ready</p>}
          {naming === null ? (
            <h2 className={`display [overflow-wrap:anywhere] ${big(v.name, "text-[clamp(26px,2.8vw,38px)]")}`}>{v.name}</h2>
          ) : (
            <form className="flex flex-wrap gap-2" onSubmit={(e) => (e.preventDefault(), naming.trim() && act(api.videoName(v.id, naming)), setNaming(null))}>
              <input autoFocus aria-label="Name of the video" value={naming} maxLength={60} onChange={(e) => setNaming(e.target.value)} onKeyDown={(e) => e.key === "Escape" && setNaming(null)} className="h-12 min-w-0 flex-[1_1_220px] rounded-xl bg-white px-4 text-ink" />
              <button type="submit" className="btn press h-12 hover:bg-white/15">Save the name</button>
            </form>
          )}
          {naming === null && <button type="button" className="quiet mt-1 text-white/75 hover:text-white" onClick={() => setNaming(v.name)}>Rename</button>}
          <dl className={`mt-4 gap-x-8 gap-y-3 ${tall && like ? "grid grid-cols-2 lg:max-xl:grid-cols-1" : "flex flex-wrap"}`}>
            {facts.map(([k, x]) => (
              <div key={k} className="min-w-0 [overflow-wrap:anywhere]"><dt className="text-[15px] text-white/70">{k}</dt><dd className="font-semibold tabular-nums">{x}</dd></div>
            ))}
          </dl>
          {!!v.notes?.length && (
            <details className="fold mt-3">
              <summary>{v.notes.length === 1 ? "1 thing" : `${v.notes.length} things`} to check yourself</summary>
              <ul className="list-disc space-y-1 pl-5 pt-2 text-white/85 [overflow-wrap:anywhere]">{v.notes.map((n) => <li key={n}>{n.replace(/^check: /, "")}</li>)}</ul>
            </details>
          )}
        </div>
        <div className={`flex flex-wrap items-center gap-3 ${tall ? "" : "lg:justify-end"}`}>
          {v.files.length > 1 && <Switch label="Shape" all={v.files.map((s) => [s, SHAPES[s]] as const)} on={show} pick={(s) => ((at.current = 0), setShape(s))} />}
          <button type="button" className="go press" disabled={!!handing} onClick={() => hand("desktop")} data-testid="to-desktop">{handing === "desktop" ? "Saving…" : "Save to my desktop"}</button>
          <button type="button" className="btn press h-12 hover:bg-white/15" disabled={!!handing || busy} onClick={() => hand("capcut")} data-testid="to-capcut">{handing === "capcut" ? "Getting it ready…" : "Open in CapCut"}</button>
          {!busy && !none && <button type="button" className="btn press h-12 hover:bg-white/15" data-testid="open-board" onClick={change}>Change it</button>}
          {done}
          <span className="px-2">{remove}</span>
          <p className={handed || handing === "capcut" ? "w-full text-mint [overflow-wrap:anywhere]" : "sr-only"} role="status">{handing === "capcut" ? "The project is being put together. CapCut opens by itself, so leave this page open. Older videos can need up to three minutes the first time." : handed}</p>
          {busy && <p className="w-full text-white/75 lg:text-right">You can change it when the video being made is done.</p>}
          {none && <p className="w-full text-white/75" role="status">The timeline of this video could not be opened.</p>}
        </div>
      </div>
    </div>
    <Versions v={v} all={all} act={act} pick={pick} />
    <Post v={v} act={act} busy={busy} />
    </div>
  );
}
