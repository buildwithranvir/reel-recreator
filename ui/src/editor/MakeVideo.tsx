import { useState } from "react";
import { api, type Director, type MadeVideo, type VideoShape } from "../api";

const time = (s: number) => (s < 60 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`);
const SHAPES: { id: VideoShape; name: string; hint: string; box: string }[] = [
  { id: "wide", name: "YouTube", hint: "16:9", box: "h-[27px] w-12" },
  { id: "tall", name: "Reels", hint: "9:16", box: "h-10 w-[23px]" },
];

/** The one button this section is about, what it is doing now, and what it made. */
export default function MakeVideo({ d, act }: { d: Director; act: (p: Promise<unknown>) => void }) {
  const [shapes, setShapes] = useState<VideoShape[]>(["wide"]);
  const [subtitles, setSubtitles] = useState(true);
  const talking = d.clips.filter((c) => c.kind === "talking" && !c.missing);
  const now = d.videos.find((v) => v.state === "working" || v.state === "waiting");
  const older = d.videos.filter((v) => v !== now);
  const raw = talking.reduce((n, c) => n + (c.seconds ?? 0), 0);
  const flip = (s: VideoShape) => setShapes((L) => (L.includes(s) ? L.filter((x) => x !== s) : [...L, s]));
  return (
    <section className="mt-6 rounded-[28px] bg-ink p-6 text-white lg:p-8" aria-labelledby="make-h" data-testid="make">
      {now ? (
        <Working v={now} act={act} />
      ) : (
        <div className="flex flex-wrap items-end justify-between gap-x-10 gap-y-6">
          <div className="max-w-[52ch]">
            <h2 id="make-h" className="display text-[34px]">Make my video</h2>
            <p className="mt-2 text-white/75">
              {talking.length
                ? `From ${talking.length === 1 ? "your clip" : `your ${talking.length} clips`} of you talking, ${time(raw)} in all. It cuts out pauses and mistakes, adds graphics and subtitles, and evens out the sound.`
                : "Add a clip of you talking below, then press the button here."}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {SHAPES.map((s) => (
              <button key={s.id} type="button" aria-pressed={shapes.includes(s.id)} data-testid={`shape-${s.id}`} onClick={() => flip(s.id)}
                className={`flex h-16 items-center gap-3 rounded-[18px] px-4 text-left ${shapes.includes(s.id) ? "bg-white text-ink" : "bg-white/10 hover:bg-white/20"}`}>
                <span className={`rounded-[5px] border-2 border-current ${s.box}`} aria-hidden />
                <span className="leading-tight"><b className="block font-semibold">{s.name}</b>{s.hint}</span>
              </button>
            ))}
            <label className="flex h-16 cursor-pointer items-center gap-2.5 px-2">
              <input type="checkbox" className="h-5 w-5 accent-sun" checked={subtitles} onChange={(e) => setSubtitles(e.target.checked)} />
              Subtitles
            </label>
            <button type="button" className="btn h-16 border-sun bg-sun px-8 text-[19px] text-ink hover:border-white hover:bg-white disabled:opacity-40" data-testid="make-go" disabled={!talking.length || !shapes.length || d.clips.some((c) => !c.ready)} onClick={() => act(api.makeVideo(shapes, subtitles))}>
              Make it
            </button>
          </div>
        </div>
      )}
      {older.length > 0 && (
        <ul className="mt-8 grid items-start gap-6 xl:grid-cols-2" data-testid="made">
          {older.map((v) => <Made key={v.id} v={v} act={act} busy={!!now} />)}
        </ul>
      )}
    </section>
  );
}

function Working({ v, act }: { v: MadeVideo; act: (p: Promise<unknown>) => void }) {
  const p = Math.round(v.done * 100);
  const spent = v.since ? Date.now() / 1000 - v.since : 0;
  return (
    <div data-testid="working">
      <div className="flex flex-wrap items-baseline justify-between gap-x-8 gap-y-2">
        <h2 id="make-h" className="display text-[34px]">Making “{v.name}”</h2>
        <button type="button" className="font-semibold hover:underline" disabled={v.doing === "stopping"} onClick={() => act(api.videoDo(v.id, "stop"))}>{v.doing === "stopping" ? "Stopping after this step" : "Stop"}</button>
      </div>
      <div className="mt-5 h-3 overflow-hidden rounded-full bg-white/15" role="progressbar" aria-valuenow={p} aria-valuemin={0} aria-valuemax={100} aria-label="Progress">
        <div className="h-full rounded-full bg-sun transition-[width] duration-500" style={{ width: `${Math.max(p, 1)}%` }} />
      </div>
      <p className="mt-3 text-white/75">
        {p}%{v.doing && v.doing !== "stopping" ? `, ${v.doing}` : ""}. Working for {time(spent)}. The graphics take longest, several minutes each. You can close this page.
      </p>
    </div>
  );
}

function Made({ v, act, busy }: { v: MadeVideo; act: (p: Promise<unknown>) => void; busy: boolean }) {
  const [shape, setShape] = useState<VideoShape>(v.files[0] ?? "wide");
  const show = v.files.includes(shape) ? shape : v.files[0];
  return (
    <li className="min-w-0 rounded-[22px] bg-white/10 p-5" data-testid="made-video">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <h3 className="title truncate">{v.name}</h3>
        <span className="text-white/75">{new Date(v.made * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</span>
      </div>
      {show ? (
        <>
          <video key={show} controls preload="metadata" className="mt-4 max-h-[62vh] w-full rounded-2xl bg-black" src={api.videoUrl(v.id, show)} />
          <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2">
            {v.files.length > 1 && v.files.map((s) => (
              <button key={s} type="button" aria-pressed={s === show} className={s === show ? "font-semibold underline underline-offset-4" : "hover:underline"} onClick={() => setShape(s)}>{s === "wide" ? "YouTube" : "Reels"}</button>
            ))}
            <a className="btn" href={api.videoUrl(v.id, show, true)}>Save the video</a>
            <span className="text-white/75">
              {v.raw && v.seconds ? `${time(v.raw)} became ${time(v.seconds)}` : ""}
              {`, ${v.graphics === 1 ? "1 graphic" : `${v.graphics} graphics`}${v.broll ? ` and ${v.broll} of your extra clips` : ""}`}
            </span>
          </div>
        </>
      ) : (
        <p className="mt-3">{v.state === "failed" ? v.error : `Stopped at ${Math.round(v.done * 100)}%. What is finished was kept.`}</p>
      )}
      {!!v.notes?.length && (
        <details className="mt-3">
          <summary className="cursor-pointer font-semibold">{v.notes.length === 1 ? "1 thing" : `${v.notes.length} things`} to check yourself</summary>
          <ul className="mt-2 list-disc pl-5 text-white/85">{v.notes.map((n) => <li key={n}>{n.replace(/^check: /, "")}</li>)}</ul>
        </details>
      )}
      <div className="mt-3 flex gap-5 text-white/75">
        {(v.state === "stopped" || v.state === "failed") && <button type="button" className="font-semibold text-white hover:underline disabled:opacity-50" disabled={busy} onClick={() => act(api.videoDo(v.id, "start"))}>Continue</button>}
        <button type="button" className="hover:underline" onClick={() => confirm("Delete this video? Your clips stay.") && act(api.videoRemove(v.id))}>Delete</button>
      </div>
    </li>
  );
}
