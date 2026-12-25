import { useEffect, useState } from "react";
import { api, type Going, type LiveJob } from "../api";
import { clock, useNow, type Act } from "./bits";

/** Asked again one second after each answer, and only while somebody looks at the page. */
function useLive(): { x: Going | null; lost: boolean } {
  const [x, set] = useState<Going | null>(null);
  const [lost, setLost] = useState(false);
  useEffect(() => {
    let on = true;
    let t = 0;
    const ask = async () => {
      window.clearTimeout(t);
      if (!document.hidden) {
        try {
          const got = await api.live();
          if (on) (set(got), setLost(false));
        } catch {
          if (on) setLost(true);
        }
      }
      if (on) t = window.setTimeout(ask, 1000);
    };
    ask();
    return () => {
      on = false;
      window.clearTimeout(t);
    };
  }, []);
  return { x, lost };
}

const long = (s: number) => {
  const m = Math.floor(Math.max(0, s) / 60);
  return s < 60 ? `${Math.floor(Math.max(0, s))} s` : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
};

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** Everything that goes on in the tool at this moment, and what it did just before. */
export default function Live({ on, act }: { on: boolean; act: Act }) {
  const { x, lost } = useLive();
  const now = useNow();
  const rest = x && [
    !x.jobs.some((j) => j.video) && "No video of yours is being made.",
    x.practice === "off" ? "Gemma’s training is off." : x.practice === "waits" ? "Gemma’s training waits until the other work is done." : x.practice === "starts" ? "Gemma’s training is about to begin." : "",
  ].filter(Boolean).join(" ");
  return (
    <section aria-labelledby="live-h" className="on-ink mb-5 rounded-[26px] bg-ink p-5 text-white lg:p-7" data-testid="live">
      <div className="flex flex-wrap items-center justify-between gap-x-12 gap-y-4">
        <h2 id="live-h" className="display flex items-center gap-3 text-[26px]">
          <span aria-hidden className={`h-3 w-3 rounded-full ${lost ? "bg-coral" : x?.jobs.length ? "alive bg-mint" : "bg-white/40"}`} />
          {lost ? "The app does not answer" : "Right now"}
        </h2>
        <button type="button" onClick={() => act(api.learning(!on))} aria-pressed={on} className={on ? "btn press hover:bg-white/15" : "go press"}>{on ? "Stop training" : "Start training"}</button>
      </div>
      {x && (
        <div className={`mt-5 grid gap-x-12 gap-y-8 border-t border-white/15 pt-6 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)] ${lost ? "opacity-50" : ""}`}>
          <div className="min-w-0">
            {x.jobs.length ? (
              <ul className="space-y-8">{x.jobs.map((j) => <Job key={j.id} j={j} now={now} />)}</ul>
            ) : <p className="text-[21px] font-semibold">Nothing is running.</p>}
            {rest && <p className={`text-white/75 ${x.jobs.length ? "mt-8 border-t border-white/15 pt-4" : "mt-2"}`}>{rest}</p>}
          </div>
          <Feed x={x} />
        </div>
      )}
      {x && <Machine x={x} />}
    </section>
  );
}

/** The two AI models that share the memory, and the graphics card they work on. */
function Machine({ x }: { x: Going }) {
  const said = (name: string) => {
    if (!x.models) return "Not running";
    const m = x.models.find((q) => q.name === name);
    if (!m) return "Resting";
    return x.jobs.some((j) => j.by === name) ? "Working" : "Ready in memory";
  };
  const L: [string, string][] = [["Gemma", said("Gemma")], ["Qwen", said("Qwen")]];
  for (const m of x.models ?? []) if (m.name !== "Gemma" && m.name !== "Qwen") L.push([m.name, "In memory"]);
  if (x.card) L.push(["Graphics card", `${x.card.busy}% busy, ${x.card.heat} °C`], ["Its memory", `${x.card.used.toFixed(1)} of ${x.card.room.toFixed(1)} GB`]);
  return (
    <dl className="mt-7 flex flex-wrap gap-x-9 gap-y-2 border-t border-white/15 pt-4 text-[15px]" data-testid="machine">
      {L.map(([k, t]) => <div key={k} className="flex gap-2"><dt className="text-white/75">{k}</dt><dd className="tabular-nums">{t}</dd></div>)}
    </dl>
  );
}

function Job({ j, now }: { j: LiveJob; now: number }) {
  const far = j.of ? Math.min(1, (j.n ?? 0) / j.of) : null;
  const small = [j.by, j.detail, j.at ? clock(Math.max(0, now - j.at)) : ""].filter(Boolean).join(", ");
  const head = <>{j.title}</>;
  return (
    <li className="min-w-0 [overflow-wrap:anywhere]" data-testid="job">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 text-white/75">
        <h3>{j.video ? <a className="font-semibold text-white underline underline-offset-4 hover:no-underline" href="#/editor">{head}</a> : <b className="font-semibold text-white">{head}</b>}</h3>
        {j.since && <span className="tabular-nums">running for {long(now - j.since)}</span>}
      </div>
      {j.done !== null && <Bar k={j.done} name="All of it" main />}
      <div className="mt-4 rounded-2xl bg-raised p-5">
        {(j.id === "practice" || j.id === "coach") && <p className="mb-3 text-[18px]" data-testid="source">{j.source ? <>Learning from the {j.source}</> : j.what === "Getting ready" ? "Getting the AI ready" : j.part.startsWith("Exam") ? "Testing itself on moments from your YouTube videos" : "Working without a video"}</p>}
        {j.part && <p className="mb-1 text-white/75">{j.part}</p>}
        <div key={`${j.what}${j.at}`} className="come">
          <p className="text-[21px] font-semibold leading-snug">{j.what || "Between two steps"}</p>
          {j.about && <p className="mt-2 line-clamp-3 text-white/85" title={j.about}>{cap(j.about)}</p>}
        </div>
        {far !== null && <Bar k={far} name="This step" />}
        {small && <p className="mt-3 tabular-nums text-white/75">{small}</p>}
      </div>
      {j.pieces.length > 0 && <Pieces L={j.pieces} />}
    </li>
  );
}

/** The graphics of a video in their order, one field each. */
function Pieces({ L }: { L: LiveJob["pieces"] }) {
  const n = (s: string) => L.filter((p) => p.state === s).length;
  const said = { done: "finished", empty: "left out, you are seen there", making: "being made", waiting: "still to come" };
  const look = { done: "bg-mint", empty: "border-2 border-white/45", making: "alive bg-sun", waiting: "bg-white/15" };
  return (
    <div className="mt-5" data-testid="pieces">
      <ol className="flex gap-1.5" aria-label="The graphics of this video">
        {L.map((p, i) => <li key={i} title={`Graphic ${i + 1}, ${said[p.state]}: ${p.text}`} className={`h-7 flex-1 rounded-md ${look[p.state]}`}><span className="sr-only">Graphic {i + 1}, {said[p.state]}</span></li>)}
      </ol>
      <p className="mt-3 flex flex-wrap gap-x-6 gap-y-1">
        {(["done", "empty", "making", "waiting"] as const).filter(n).map((s) => (
          <span key={s} className="flex items-center gap-2"><span aria-hidden className={`h-3.5 w-3.5 shrink-0 rounded ${look[s]}`} />{n(s)} {said[s]}</span>
        ))}
      </p>
    </div>
  );
}

function Bar({ k, name, main }: { k: number; name: string; main?: boolean }) {
  const p = Math.floor(k * 100);
  return (
    <div className="mt-3 flex items-center gap-4">
      <div className={`flex-1 overflow-hidden rounded-full bg-white/15 ${main ? "h-3" : "h-2"}`} role="progressbar" aria-label={name} aria-valuemin={0} aria-valuemax={100} aria-valuenow={p}>
        <div className={`h-full w-full origin-left transition-transform duration-700 ease-(--ease-out-strong) ${main ? "bg-mint" : "bg-white"}`} style={{ transform: `scaleX(${k})` }} />
      </div>
      <span className="font-semibold tabular-nums">{p}%</span>
    </div>
  );
}

/** The latest finished steps of everything, newest first. */
function Feed({ x }: { x: Going }) {
  const many = new Set(x.feed.map((f) => f.from)).size > 1;
  const day = new Date(x.at * 1000).toDateString();
  const when = (s: number) => {
    const d = new Date(s * 1000);
    const t = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
    return d.toDateString() === day ? t : `${d.toLocaleDateString([], { day: "numeric", month: "short" })}, ${t}`;
  };
  return (
    <div className="min-w-0">
      <h3 className="title" id="feed-h">Just done</h3>
      {x.feed.length ? (
        <ol tabIndex={0} aria-labelledby="feed-h" data-testid="feed" className="thin mt-3 max-h-[300px] overflow-y-auto pr-3 [overflow-wrap:anywhere]">
          {x.feed.map((f) => (
            <li key={`${f.at}${f.from}${f.what}`} className="come border-t border-white/15 py-3 first:border-t-0 first:pt-0">
              <p className="flex justify-between gap-5"><span>{f.graphic ? `Graphic ${f.graphic}: ${f.what.charAt(0).toLowerCase()}${f.what.slice(1)}` : f.what}</span><time className="shrink-0 tabular-nums text-white/75">{when(f.at)}</time></p>
              {(f.result || f.about) && <p className="line-clamp-3 text-white/75" title={f.result || f.about || ""}>{cap(f.result || f.about || "")}</p>}
              {f.source && <p className="text-[15px] text-white/75">From the {f.source}</p>}
              {many && <p className="text-[15px] text-white/60">{f.from}</p>}
            </li>
          ))}
        </ol>
      ) : <p className="mt-2 text-white/75">Every finished step will stand here.</p>}
    </div>
  );
}
