import { api, type MadeVideo, type ShelfItem, type Step } from "../api";
import { big, plain, SHAPES, Tick, time, useNow, type Act } from "./bits";
import Board from "./Board";

const STEPS: { id: Step; name: string; like?: string }[] = [
  { id: "hear", name: "Listen to your clips", like: "Listen, and measure the reel" },
  { id: "plan", name: "Read the script", like: "Match your lines to the reel" },
  { id: "graphics", name: "Make the graphics" },
  { id: "film", name: "Put the video together" },
  { id: "check", name: "Check the result" },
];

/** A video being made: how far, what is done right now, and the strip filling up. */
export default function Working({ v, act, clips }: { v: MadeVideo; act: Act; clips: ShelfItem[] }) {
  const now = useNow();
  const p = Math.floor(v.done * 100);
  const steps = <Steps v={v} now={now} />;
  return (
    <div className="p-5 lg:p-7" data-testid="working">
      <div className="flex items-end justify-between gap-x-8">
        <div className="min-w-0">
          <h2 className={`display [overflow-wrap:anywhere] ${big(v.name, "text-[clamp(26px,3vw,42px)]")}`}>Making “{v.name}”</h2>
          <p className="mt-2 text-white/75">Working for {time(Math.max(0, v.since ? now - v.since : 0))}. {left(v, now)}</p>
        </div>
        <b className="display shrink-0 text-[clamp(40px,5vw,68px)] tabular-nums">{p}%</b>
      </div>
      <div className="mt-4 flex items-center gap-5">
        <div className="h-3 flex-1 overflow-hidden rounded-full bg-white/15" role="progressbar" aria-valuenow={p} aria-valuemin={0} aria-valuemax={100} aria-label="Progress">
          <div className="h-full w-full origin-left bg-sun transition-transform duration-700 ease-(--ease-out-strong)" style={{ transform: `scaleX(${Math.max(v.done, 0.01)})` }} />
        </div>
        <button type="button" className="btn press hover:bg-white/15" disabled={v.doing === "stopping"} onClick={() => act(api.videoDo(v.id, "stop"))}>{v.doing === "stopping" ? "Stopping" : "Stop"}</button>
      </div>
      <div className="mt-7">
        <Board v={v} act={act} clips={clips} side={steps} log={<Log v={v} />}
          before={
            <>
              <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[minmax(0,1.6fr)_minmax(290px,1fr)]">
                <Hearing v={v} clips={clips} />
                {steps}
              </div>
              <Raw v={v} clips={clips} />
              <div className="mt-8"><Log v={v} /></div>
            </>
          } />
      </div>
      <p className="mt-7 text-white/75" data-testid="local">All of this runs on your laptop.{local(v.outside)} You can close this page, it keeps working until you press Shut down.</p>
    </div>
  );
}

const talk = (clips: ShelfItem[]) => clips.filter((c) => c.kind === "talking" && !c.missing);
/** How far a part is, 0 to 1; null: it cannot be told. */
const share = (v: MadeVideo) => {
  const x = v.progress?.log.at(-1);
  return x?.live && x.of ? Math.min(1, (x.n ?? 0) / x.of) : null;
};

/** The clip it listens to, before there is anything else to look at. */
function Hearing({ v, clips }: { v: MadeVideo; clips: ShelfItem[] }) {
  const L = talk(clips);
  const n = v.progress?.clip?.n;
  const c = L[(n ?? 1) - 1] ?? L[0];
  return (
    <div data-film className="relative aspect-video w-full overflow-hidden rounded-xl bg-black">
      {c && <img key={c.id} src={api.directorThumb("clips", c.id)} alt="" className="come h-full w-full object-cover" />}
      <p className="absolute left-3 top-3 rounded-lg bg-black/70 px-2.5 py-1 text-[15px]">{n && v.progress?.step === "hear" ? `Clip ${n} of ${L.length}` : "Your clips"}</p>
    </div>
  );
}

/** Your clips as they came in. When the cuts are decided, this strip becomes the timeline. */
function Raw({ v, clips }: { v: MadeVideo; clips: ShelfItem[] }) {
  const L = talk(clips);
  const step = v.progress?.step;
  const n = step === "hear" ? (v.progress?.clip?.n ?? 0) - 1 : step ? L.length : -1;
  return (
    <div className="mt-6">
      <h3 className="title">Your clips</h3>
      <ol className="strip mt-3 flex gap-1 overflow-hidden rounded-lg">
        {L.map((c, i) => (
          <li key={c.id} className="relative h-[84px] min-w-0 overflow-hidden rounded-md bg-white/12 bg-repeat-x" style={{ flex: `${Math.max(1, c.seconds ?? 1)} 0 36px`, backgroundImage: `url("${api.directorThumb("clips", c.id)}")`, backgroundSize: "auto 100%" }}>
            <span aria-hidden className="absolute inset-0 origin-right bg-ink/75 transition-transform duration-700 ease-linear" style={{ transform: `scaleX(${i < n ? 0 : i === n ? 1 - (share(v) ?? 0) : 1})` }} />
            <span className="absolute inset-x-0 bottom-0 truncate bg-ink/80 px-2 py-1 text-[14px]">{plain(c.name)}</span>
          </li>
        ))}
      </ol>
      <p className="mt-2 text-white/75">{step === "hear" ? "It listens to every word first." : "Now it decides what stays and what is cut out."} Then this strip becomes your timeline.</p>
    </div>
  );
}

function Steps({ v, now }: { v: MadeVideo; now: number }) {
  const g = v.progress;
  const at = STEPS.findIndex((s) => s.id === g?.step);
  return (
    <ol data-testid="steps">
      {STEPS.map((s, i) => {
        const took = g?.took?.[s.id];
        const past = i < at;
        const here = i === at;
        return (
          <li key={s.id} aria-current={here ? "step" : undefined} className="relative flex gap-3.5 pb-4 last:pb-0">
            {i < STEPS.length - 1 && <span aria-hidden className={`absolute bottom-0 left-[11px] top-6 w-0.5 ${past ? "bg-mint" : "bg-white/20"}`} />}
            <span aria-hidden className={`grid h-6 w-6 shrink-0 place-items-center rounded-full transition-colors duration-300 ${past ? "bg-mint text-ink" : here ? "bg-sun" : "border-2 border-white/40"}`}>
              {past ? <Tick /> : here && <span className="alive h-2.5 w-2.5 rounded-full bg-ink" />}
            </span>
            <div className="min-w-0 flex-1">
              <p className={`flex items-baseline justify-between gap-4 ${here ? "text-[18px] font-semibold" : past ? "" : "text-white/70"}`}>
                {(v.like && s.like) || s.name}
                <span className="shrink-0 text-[15px] font-normal tabular-nums text-white/75">{past ? (took && took >= 1 ? time(took) : "Done") : ""}</span>
              </p>
              {here && <Now v={v} now={now} />}
            </div>
          </li>
        );
      })}
      {at < 0 && <li className="mt-4 text-white/75">Starting.</li>}
    </ol>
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
  const g = v.progress!;
  const q = g.step === "graphics" ? g.graphic : undefined;
  const x = g.log.at(-1)?.live ? g.log.at(-1) : undefined;
  const far = share(v);
  const shape = q?.shape ?? (g.step === "film" ? g.shape : undefined);
  const about = [
    q ? `${time(Math.max(0, now - g.since))} on this graphic so far.` : "",
    shape && v.shapes.length > 1 ? `This is for ${SHAPES[shape]}.` : "",
    g.raw && g.cut ? `Your ${time(g.raw)} of clips became ${time(g.cut)}.` : "",
  ].filter(Boolean);
  return (
    <div className="mt-2.5 min-w-0 rounded-xl bg-white/10 p-4 [overflow-wrap:anywhere]" data-testid="now">
      {q && <p className="mb-3 line-clamp-2 text-white/75" title={q.text}>Graphic {q.n} of {q.of}{q.text && `, for “${q.text}”`}</p>}
      <div key={x?.what ?? v.doing} className="come">
        <p className="font-semibold">{x?.what ?? (v.doing ? v.doing.charAt(0).toUpperCase() + v.doing.slice(1) : "Working")}</p>
        {x?.about && <p className="mt-1">{x.about}</p>}
      </div>
      {far !== null && (
        <div className="mt-3 flex items-center gap-4">
          <div className="h-2 flex-1 overflow-hidden rounded-full bg-white/15" role="progressbar" aria-valuenow={Math.round(far * 100)} aria-valuemin={0} aria-valuemax={100} aria-label="This part">
            <div className="h-full w-full origin-left bg-white transition-transform duration-700 ease-(--ease-out-strong)" style={{ transform: `scaleX(${far})` }} />
          </div>
          <span className="tabular-nums">{Math.round(far * 100)}%</span>
        </div>
      )}
      {x && <p className="mt-2 text-[15px] tabular-nums text-white/75">{x.by ? `${x.by}: ` : ""}{x.detail ? `${x.detail}, ` : ""}{time(Math.max(0, now - x.at))}</p>}
      {about.length > 0 && <p className="mt-2 text-[15px] text-white/75">{about.join(" ")}</p>}
    </div>
  );
}

/** Everything it did, newest first. */
function Log({ v }: { v: MadeVideo }) {
  const L = (v.progress?.log ?? []).filter((x) => !x.live).reverse();
  if (!L.length) return null;
  return (
    <div className="min-w-0">
      <h3 className="title" id="log-h">Done so far</h3>
      <ol tabIndex={0} aria-labelledby="log-h" data-testid="log" className="thin mt-3 max-h-[320px] overflow-y-auto pr-3 [overflow-wrap:anywhere]">
        {L.map((x) => (
          <li key={`${x.at}${x.what}`} className="grid grid-cols-[1fr_auto] gap-x-5 border-t border-white/15 py-2.5">
            <span className="min-w-0">
              {x.graphic ? `Graphic ${x.graphic}: ${x.what.charAt(0).toLowerCase()}${x.what.slice(1)}` : x.what}
              {(x.result || x.about) && <span className="block text-white/75">{x.result || x.about}</span>}
            </span>
            <span className="text-right text-[15px] tabular-nums text-white/75">
              {new Date(x.at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
              {x.took >= 1 && <span className="block">{time(x.took)}</span>}
            </span>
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
