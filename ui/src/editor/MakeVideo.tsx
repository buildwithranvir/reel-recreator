import { useEffect, useState } from "react";
import { api, type Director, type MadeVideo, type Step, type VideoShape } from "../api";
import Guard from "../components/Guard";
import Board from "./Board";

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
  const running = d.videos.filter((v) => v.state === "working" || v.state === "waiting").sort((a, b) => a.made - b.made);
  const older = d.videos.filter((v) => !running.includes(v));
  const kimi = d.brand.kimi_key && !running.some((v) => v.who === "kimi");  // free, and with a key
  const [open, setOpen] = useState<string | null>(null);
  const making = running.at(-1)?.id;
  useEffect(() => {
    if (making) setOpen(making);  // and it stays open when the video is done
  }, [making]);
  const shown = d.videos.find((v) => v.id === open) ?? running[0];
  const raw = talking.reduce((n, c) => n + (c.seconds ?? 0), 0);
  const flip = (s: VideoShape) => setShapes((L) => (L.includes(s) ? L.filter((x) => x !== s) : [...L, s]));
  return (
    <section className="mt-6 rounded-[28px] bg-ink p-6 text-white lg:p-8" aria-labelledby="make-h" data-testid="make">
      {running.length ? (
        <div className={running.length > 1 ? "grid gap-x-12 gap-y-14 xl:grid-cols-2" : ""}>
          {running.map((v) => <Working key={v.id} v={v} act={act} two={running.length > 1} kimi={kimi} open={shown?.id === v.id} onOpen={() => setOpen(v.id)} />)}
        </div>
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
      {shown && <Guard key={shown.id} what="The timeline"><Board v={shown} act={act} /></Guard>}
      {older.length > 0 && (
        <ul className="mt-8 grid items-start gap-6 xl:grid-cols-2" data-testid="made">
          {older.map((v) => <Made key={v.id} v={v} act={act} busy={running.some((r) => r.who === v.who)} kimi={kimi} open={shown?.id === v.id} onOpen={() => setOpen(open === v.id ? null : v.id)} />)}
        </ul>
      )}
    </section>
  );
}

const STEPS: { id: Step; name: string }[] = [
  { id: "hear", name: "Listen to your clips" },
  { id: "plan", name: "Read the script" },
  { id: "graphics", name: "Make the graphics" },
  { id: "film", name: "Put the video together" },
  { id: "check", name: "Check the result" },
];

const ask = (v: MadeVideo, act: (p: Promise<unknown>) => void) =>
  confirm("Your script and test pictures of the graphics go to NVIDIA, who may use them to improve their AI. Your clips and voice stay here. Make this video with Kimi?") && act(api.videoDo(v.id, "compare"));

function Working({ v, act, two, kimi, open, onOpen }: { v: MadeVideo; act: (p: Promise<unknown>) => void; two: boolean; kimi: boolean; open: boolean; onOpen: () => void }) {
  const p = Math.floor(v.done * 100);
  const g = v.progress;
  const now = Date.now() / 1000;
  const at = STEPS.findIndex((s) => s.id === g?.step);
  return (
    <div className="min-w-0" data-testid="working">
      <div className="flex flex-wrap items-baseline justify-between gap-x-8 gap-y-2">
        <h2 id={open ? "make-h" : undefined} className={`display min-w-0 [overflow-wrap:anywhere] ${two ? "text-[28px]" : "text-[34px]"}`}>{two ? `${v.who === "kimi" ? "Kimi" : "Gemma"} makes “${v.name}”` : `Making “${v.name}”`}</h2>
        <button type="button" className="font-semibold hover:underline" disabled={v.doing === "stopping"} onClick={() => act(api.videoDo(v.id, "stop"))}>{v.doing === "stopping" ? "Stopping" : "Stop"}</button>
      </div>
      <div className="mt-5 flex items-center gap-5">
        <div className="h-4 flex-1 overflow-hidden rounded-full bg-white/15" role="progressbar" aria-valuenow={p} aria-valuemin={0} aria-valuemax={100} aria-label="Progress">
          <div className="h-full rounded-full bg-sun transition-[width] duration-500" style={{ width: `${Math.max(p, 1)}%` }} />
        </div>
        <b className="display text-[34px] tabular-nums">{p}%</b>
      </div>
      <p className="mt-2 text-white/75">
        Working for {time(v.since ? now - v.since : 0)}. {left(v, now)}
      </p>
      <div className={`mt-7 grid gap-x-12 gap-y-7 ${two ? "" : "lg:grid-cols-[300px_1fr]"}`}>
        <ol className="space-y-2.5" data-testid="steps">
          {STEPS.map((s, i) => {
            const took = g?.took?.[s.id];
            return (
              <li key={s.id} aria-current={i === at ? "step" : undefined} className={`flex items-baseline justify-between gap-4 ${i === at ? "font-semibold" : i < at ? "text-white/75" : "text-white/60"}`}>
                <span className="flex items-baseline gap-3">
                  <span aria-hidden className={`h-2.5 w-2.5 shrink-0 rounded-full ${i < at ? "bg-white" : i === at ? "bg-sun" : "border border-white/60"}`} />
                  {s.name}
                </span>
                <span className="shrink-0 font-normal tabular-nums">{i < at ? (took && took >= 1 ? time(took) : "done") : i === at ? "now" : ""}</span>
              </li>
            );
          })}
        </ol>
        <Now v={v} now={now} />
      </div>
      <Log v={v} />
      <div className="mt-6 flex flex-wrap gap-3 empty:hidden">
        {two && !open && <button type="button" className="btn hover:bg-white/15" onClick={onOpen}>Show its timeline</button>}
        {kimi && v.who !== "kimi" && g?.step && g.step !== "hear" && <button type="button" className="btn hover:bg-white/15" data-testid="compare" onClick={() => ask(v, act)}>Let Kimi make it too, at the same time</button>}
      </div>
      <p className="mt-6 text-white/75" data-testid="local">{v.who === "kimi" ? "Kimi thinks at NVIDIA for this video: your script and test pictures of the graphics go there. Your clips and your voice stay on your laptop." : `All of this runs on your laptop.${local(v.outside)}`} You can close this page, it keeps working.</p>
    </div>
  );
}

/** Only from times measured in this video: no number is shown before there is one. */
function left(v: MadeVideo, now: number): string {
  const g = v.progress;
  if (g?.step !== "graphics" || !g.graphic) return g?.step === "film" || g?.step === "check" ? "The graphics are done, the rest is quicker." : "The graphics take longest, several minutes each.";
  if (!g.each.length) return v.files.length ? "Graphics that did not change are used again, so this is quicker than the first time." : "How long it will take can be told after the first graphic.";
  const each = g.each.reduce((a, b) => a + b, 0) / g.each.length;
  const s = each * (g.graphic.total - g.graphic.at - 1) + Math.max(30, each - (now - g.since));
  return `About ${Math.max(1, Math.round(s / 60))} min until the graphics are done, then the video is put together.`;
}

/** The very thing being done now: for which words, by which program, how far. */
function Now({ v, now }: { v: MadeVideo; now: number }) {
  const g = v.progress;
  if (!g?.step) return <p>Starting.</p>;
  const q = g.step === "graphics" ? g.graphic : undefined;
  const x = g.log.at(-1)?.live ? g.log.at(-1) : undefined;
  const far = x?.of ? Math.min(100, Math.round(((x.n ?? 0) / x.of) * 100)) : null;
  const shape = q?.shape ?? (g.step === "film" ? g.shape : undefined);
  return (
    <div className="min-w-0 [overflow-wrap:anywhere]" data-testid="now">
      {q && <p className="max-w-[70ch] text-white/75">Graphic {q.n} of {q.of}, for when you say: “{q.text}”</p>}
      <h3 className={`title ${q ? "mt-3" : ""}`}>{x?.what ?? (v.doing ? v.doing.charAt(0).toUpperCase() + v.doing.slice(1) : "Working")}</h3>
      {x?.about && <p className="mt-1.5 max-w-[70ch]">{x.about}</p>}
      {far !== null && (
        <div className="mt-3 flex max-w-[560px] items-center gap-4">
          <div className="h-2 flex-1 overflow-hidden rounded-full bg-white/15" role="progressbar" aria-valuenow={far} aria-valuemin={0} aria-valuemax={100} aria-label="This part">
            <div className="h-full rounded-full bg-white transition-[width] duration-500" style={{ width: `${far}%` }} />
          </div>
          <span className="tabular-nums">{far}%</span>
        </div>
      )}
      {x && <p className="mt-2 max-w-[70ch] text-white/75 tabular-nums">{x.by ? `${x.by}: ` : ""}{x.detail ? `${x.detail}, ` : ""}{time(Math.max(0, now - x.at))}</p>}
      <p className="mt-4 text-white/75">
        {q ? `${time(Math.max(0, now - g.since))} on this graphic so far. ` : ""}
        {shape && v.shapes.length > 1 ? `This is for ${shape === "wide" ? "YouTube" : "Reels"}. ` : ""}
        {g.raw && g.cut ? `Your ${time(g.raw)} of clips became ${time(g.cut)}.` : ""}
      </p>
    </div>
  );
}

/** Everything it did, newest first. */
function Log({ v }: { v: MadeVideo }) {
  const L = (v.progress?.log ?? []).filter((x) => !x.live).reverse();
  if (!L.length) return null;
  return (
    <div className="mt-8">
      <h3 className="title" id={`log-${v.id}`}>Done so far</h3>
      <ol tabIndex={0} aria-labelledby={`log-${v.id}`} data-testid="log" className="mt-3 max-h-[320px] overflow-y-auto pr-3 [overflow-wrap:anywhere]">
        {L.map((x) => (
          <li key={`${x.at}${x.what}`} className="grid grid-cols-[1fr_auto] gap-x-5 border-t border-white/15 py-2.5 sm:grid-cols-[84px_1fr_auto]">
            <span className="hidden tabular-nums text-white/75 sm:block">{new Date(x.at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
            <span className="min-w-0">
              {x.graphic ? `Graphic ${x.graphic}: ${x.what.charAt(0).toLowerCase()}${x.what.slice(1)}` : x.what}
              {(x.result || x.about) && <span className="block max-w-[90ch] text-white/75">{x.result || x.about}</span>}
            </span>
            <span className="tabular-nums text-white/75">{x.took >= 1 ? time(x.took) : ""}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}

function local(n: number | null): string {
  if (n === null) return "";
  return n === 0 ? " Checked while it works: no connection to the internet is open." : ` The app has ${n} connection${n > 1 ? "s" : ""} to the internet open right now. Making the video does not need any.`;
}

function Made({ v, act, busy, kimi, open, onOpen }: { kimi: boolean; v: MadeVideo; act: (p: Promise<unknown>) => void; busy: boolean; open: boolean; onOpen: () => void }) {
  const [shape, setShape] = useState<VideoShape>(v.files[0] ?? "wide");
  const show = v.files.includes(shape) ? shape : v.files[0];
  return (
    <li className="min-w-0 rounded-[22px] bg-white/10 p-5" data-testid="made-video">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <h3 className="title truncate">{v.name}, by {v.who === "kimi" ? "Kimi" : v.ai ?? "Gemma"}</h3>
        <span className="text-white/75">{new Date(v.made * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</span>
      </div>
      {show ? (
        <>
          <video key={show + v.file} controls preload="metadata" className="mt-4 max-h-[62vh] w-full rounded-2xl bg-black" src={api.videoUrl(v.id, show, false, v.file)} />
          <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2">
            {v.files.length > 1 && v.files.map((s) => (
              <button key={s} type="button" aria-pressed={s === show} className={s === show ? "font-semibold underline underline-offset-4" : "hover:underline"} onClick={() => setShape(s)}>{s === "wide" ? "YouTube" : "Reels"}</button>
            ))}
            {!busy && <button type="button" className="btn hover:bg-white/15" data-testid="open-board" onClick={onOpen}>{open ? "Close the timeline" : "Edit in the timeline"}</button>}
            {kimi && v.who !== "kimi" && <button type="button" className="btn hover:bg-white/15" data-testid="compare" onClick={() => ask(v, act)}>Compare with Kimi</button>}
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
