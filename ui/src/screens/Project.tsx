import { useEffect, useRef, useState } from "react";
import { api, ApiError, type ApiErrorBody, type Health, type Job, type Plan, type ShotChange, type WordChange } from "../api";
import ErrorBox from "../components/ErrorBox";
import { go } from "../App";
import Layers from "./Layers";
import ShotList from "./ShotList";

const TR: Record<string, string> = {
  flash: "Flash", whipl: "Whip left", whipr: "Whip right", whipu: "Whip up", whipd: "Whip down", zoomin: "Zoom through",
  zoomout: "Zoom back", spin: "Spin", burn: "Light burn", blink: "Blink", mask: "From behind you",
};
const FX: Record<string, string> = { pflash: "White flash on you", light: "Light on you" };
const ZOOM: [string, string][] = [["reference", "Same as the reel"], ["none", "None"], ["in", "Slow in"], ["out", "Slow out"]];
const SPOT = ["Centre", "Bottom", "Top", "Left", "Right", "Bottom left", "Bottom right"];

export type Tab = "shots" | "edit" | "layers";

/** One reel: what to film for it, the edit, and its separated layers. */
export default function Project({ id, tab, health }: { id: string; tab: Tab | null; health: Health | null }) {
  const [job, setJob] = useState<Job | null>(null);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const [run, setRun] = useState(0);
  const fail = (e: unknown) => setErr(e instanceof ApiError ? e.body : { code: "network", message: "ReelForge is not answering.", fix: "Start ReelForge again." });

  useEffect(() => {
    const refresh = () => api.job(id).then(setJob).catch(fail);
    refresh();
    const es = new EventSource(api.eventsUrl(id));
    es.addEventListener("state", (e) => {
      const s = JSON.parse((e as MessageEvent).data);
      setJob((j) => (j ? { ...j, status: s.status, stages: s.stages, error: s.error, progress: s.progress } : j));
    });
    es.addEventListener("end", () => {
      es.close();
      refresh();
    });
    return () => es.close();
  }, [id, run]);

  if (!job) return <div className="p-8">{err ? <ErrorBox error={err} /> : <span className="text-neutral-400">Loading…</span>}</div>;
  const active = job.status === "queued" || job.status === "running";
  const study = job.phase === "study";
  const apart = study ? job.stages.study?.status === "done" : true; // the shots are known
  const again = () => (setErr(null), setRun((n) => n + 1));
  const remake = job.kind === "remake";
  const now: Tab = !remake ? "layers" : tab ?? (study ? "shots" : "edit");
  const tabs: [Tab, string][] = remake ? [["shots", "Shot list"], ["edit", "Edit"], ["layers", "Layers"]] : [["layers", "Layers"]];
  const progress = <Progress job={job} active={active} onStop={() => api.cancel(id).catch(fail)} />;

  return (
    <div className="px-5 pb-16 pt-7 lg:px-12">
      <h1 className="truncate text-[26px] font-semibold text-white">{job.title || "Your reel"}</h1>
      <nav aria-label="Parts of this project" className="mb-7 mt-3 flex gap-7 border-b border-neutral-800 text-[16px]">
        {tabs.map(([k, label]) => (
          <a key={k} data-testid={`tab-${k}`} href={`#/project/${id}/${k}`} aria-current={now === k ? "page" : undefined} className={`-mb-px border-b-2 py-2.5 font-semibold ${now === k ? "border-go text-white" : "border-transparent text-neutral-300 hover:text-white"}`}>
            {label}
          </a>
        ))}
      </nav>
      <div className="mb-5 empty:hidden">
        <ErrorBox error={err ?? (job.status === "failed" && now !== "layers" ? job.error : null)} />
      </div>
      {now === "layers" ? (
        <Layers project={job} health={health} onChange={again} />
      ) : now === "shots" ? (
        study && !(apart && (active || job.status === "done")) ? (
          progress
        ) : (
          <ShotList job={job} wait={!active ? "" : study ? "Still reading the captions" : "Editing now"} onError={setErr} onStart={() => (again(), go(`/project/${id}/edit`))} />
        )
      ) : study ? (
        <div className="max-w-xl">
          <h2 className="heading">No edit yet</h2>
          <p className="mt-2 text-[16px] text-neutral-300">Go through the shot list, add the clips you can, then press Edit it.</p>
          <a className="btn-primary mt-5" href={`#/project/${id}/shots`}>
            Open the shot list
          </a>
        </div>
      ) : job.status === "done" ? (
        <Result key={run} job={job} onError={setErr} onAgain={again} />
      ) : (
        progress
      )}
    </div>
  );
}

function Progress({ job, active, onStop }: { job: Job; active: boolean; onStop: () => void }) {
  const steps = job.labels ?? [];
  const at = steps.find((s) => job.stages[s.key]?.status === "running");
  const p = at ? job.progress?.[at.key] : undefined;
  const study = job.phase === "study";
  return (
    <div className="max-w-2xl">
      <h2 className="heading">{active ? (study ? "Reading the reel" : "Editing your reel") : job.status === "cancelled" ? "Stopped" : "It did not finish"}</h2>
      <p data-testid="job-status" className="mt-2 text-[16px] text-neutral-300">
        {job.status === "queued" ? "Waiting for its turn." : active ? "You can leave this page. It carries on." : study ? "Drop the reel in again." : "Your reel and clips are safe."}
      </p>
      <ol className="mt-5 space-y-1">
        {steps.map((s) => {
          const st = job.stages[s.key]?.status ?? "pending";
          const on = st === "running";
          return (
            <li key={s.key} className={`px-4 py-2.5 ${on ? "bg-film" : ""}`}>
              <div className="flex items-center gap-3 text-[14px]">
                <span
                  className={`h-2 w-2 shrink-0 rounded-full ${on ? "animate-pulse bg-go" : st === "done" ? "bg-emerald-400" : st === "failed" ? "bg-red-400" : "bg-neutral-700"}`}
                  aria-hidden
                />
                <span className={on ? "font-medium text-white" : st === "done" ? "text-neutral-300" : "text-neutral-400"}>{s.label}</span>
                <span className="ml-auto truncate text-[13px] tabular-nums text-neutral-400">
                  {on ? p?.message : st === "done" ? job.stages[s.key].summary : st === "skipped" ? "Skipped" : ""}
                </span>
              </div>
              {on && (
                <div className="mt-2.5 h-1 overflow-hidden bg-neutral-800">
                  <div className="h-full bg-go transition-all duration-500" style={{ width: `${Math.max(3, (p?.progress ?? 0) * 100)}%` }} />
                </div>
              )}
            </li>
          );
        })}
      </ol>
      {active && (
        <button className="btn mt-6" onClick={onStop}>
          Stop
        </button>
      )}
      {!active && !study && (
        <a className="btn-primary mt-6" href={`#/project/${job.id}/shots`}>
          Try again
        </a>
      )}
    </div>
  );
}

function Result({ job, onError, onAgain }: { job: Job; onError: (e: ApiErrorBody | null) => void; onAgain: () => void }) {
  const mine = useRef<HTMLVideoElement>(null);
  const ref = useRef<HTMLVideoElement>(null);
  const [compare, setCompare] = useState(false);
  const [note, setNote] = useState("");
  const v = `?v=${job.finished ?? 0}`;

  // the reference follows the edit, silently
  const sync = () => {
    const a = mine.current, b = ref.current;
    if (!a || !b) return;
    if (Math.abs(a.currentTime - b.currentTime) > 0.12) b.currentTime = a.currentTime;
    if (a.paused !== b.paused) void (a.paused ? b.pause() : b.play().catch(() => undefined));
  };

  async function act(fn: () => Promise<unknown>, ok: string) {
    onError(null);
    setNote("");
    try {
      await fn();
      setNote(ok);
    } catch (e) {
      onError(e instanceof ApiError ? e.body : null);
    }
  }

  const player = "max-h-[66vh] w-full bg-black";
  return (
    <>
      <div className="film -mx-5 lg:-mx-12">
      <div data-testid="result" className={`px-5 lg:px-12 ${compare ? "grid gap-4 md:grid-cols-2" : "mx-auto max-w-5xl"}`}>
        {compare && (
          <figure>
            <video ref={ref} src={api.fileUrl(job.id, "source")} muted playsInline className={player} />
            <figcaption className="mt-2 text-[13px] text-neutral-400">The reel</figcaption>
          </figure>
        )}
        <figure>
          <video ref={mine} src={api.fileUrl(job.id, "final") + v} controls playsInline className={player} onTimeUpdate={sync} onPlay={sync} onPause={sync} onSeeked={sync} />
          {compare && <figcaption className="mt-2 text-[13px] text-neutral-400">Yours</figcaption>}
        </figure>
      </div>
      </div>
      <div className="mt-5 flex flex-wrap items-center gap-3">
        <button className="btn-primary" onClick={() => act(() => api.openCapcut(job.id), "CapCut is opening. Your edit is the newest project.")}>
          Open in CapCut
        </button>
        <a className="btn" href={api.fileUrl(job.id, "final", true)}>
          Save video
        </a>
        <button className="btn" onClick={() => setCompare(!compare)} aria-pressed={compare}>
          {compare ? "Hide the reel" : "Compare with the reel"}
        </button>
        <span role="status" className="text-[15px] text-go">
          {note}
        </span>
      </div>
      <Verdict job={job} onError={onError} />
      <Tune job={job} onError={onError} onAgain={onAgain} seek={(t) => mine.current && ((mine.current.currentTime = t), mine.current.scrollIntoView({ behavior: "smooth", block: "center" }))} />
    </>
  );
}

const ASK: [string, string][] = [["clips", "Clip choice"], ["transitions", "Transitions"], ["zooms", "Zooms"], ["text", "Text"], ["effects", "Flashes on you"]];

/** What was good and bad: the next edit is planned with it. */
function Verdict({ job, onError }: { job: Job; onError: (e: ApiErrorBody | null) => void }) {
  const [v, setV] = useState<Record<string, number>>({});
  const [note, setNote] = useState("");
  const [learned, setLearned] = useState<string[] | null>(null);
  const some = Object.values(v).some(Boolean) || note.trim();

  async function send() {
    onError(null);
    try {
      setLearned((await api.verdict(job.id, { verdict: v, note })).learned);
    } catch (e) {
      onError(e instanceof ApiError ? e.body : null);
    }
  }

  return (
    <section className="mt-10 max-w-3xl" data-testid="verdict">
      <h2 className="heading">How did it do?</h2>
      {learned ? (
        <div role="status" className="mt-4 space-y-1 text-[17px] text-white">
          {learned.map((x) => (
            <p key={x}>{x}</p>
          ))}
          {!learned.length && <p>Noted.</p>}
          <p className="text-[15px] text-neutral-300">
            Used from the next edit on. <a className="underline underline-offset-4" href="#/learning">See what it has learned</a>
          </p>
        </div>
      ) : (
        <>
          <div className="mt-4 grid gap-x-10 sm:grid-cols-2">
            {ASK.map(([k, label]) => (
              <div key={k} role="group" aria-label={label} className="flex items-center justify-between gap-3 border-b border-neutral-700 py-2">
                <span className="text-[16px] text-neutral-100">{label}</span>
                <span className="flex gap-1.5">
                  {([[1, "Good"], [-1, "Bad"]] as const).map(([x, t]) => (
                    <button
                      key={t}
                      aria-pressed={v[k] === x}
                      onClick={() => setV({ ...v, [k]: v[k] === x ? 0 : x })}
                      className={`rounded-[3px] px-3 py-1 text-[15px] font-semibold ${v[k] === x ? (x > 0 ? "bg-go text-ink" : "bg-ember-600 text-white") : "text-neutral-300 hover:text-white"}`}
                    >
                      {t}
                    </button>
                  ))}
                </span>
              </div>
            ))}
          </div>
          <input aria-label="Anything else" className="field mt-4" placeholder="Anything else? Saved as a note" value={note} onChange={(e) => setNote(e.target.value)} />
          <button className="btn-primary mt-4" disabled={!some} onClick={send}>
            Teach it
          </button>
        </>
      )}
    </section>
  );
}

function Tune({ job, onError, onAgain, seek }: { job: Job; onError: (e: ApiErrorBody | null) => void; onAgain: () => void; seek: (t: number) => void }) {
  const [plan, setPlan] = useState<Plan | null>(null);
  const [shots, setShots] = useState<Record<number, ShotChange>>({});
  const [words, setWords] = useState<Record<number, WordChange>>({});
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.plan(job.id).then(setPlan).catch((e) => onError(e instanceof ApiError ? e.body : null));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.id]);
  if (!plan) return null;

  const shot = (i: number, c: Omit<ShotChange, "i">) => setShots((s) => ({ ...s, [i]: { ...s[i], ...c, i } }));
  const word = (i: number, c: Omit<WordChange, "i">) => setWords((w) => ({ ...w, [i]: { ...w[i], ...c, i } }));
  const n = Object.keys(shots).length + Object.keys(words).length;

  async function apply() {
    setBusy(true);
    onError(null);
    try {
      await api.savePlan(job.id, { shots: Object.values(shots), words: Object.values(words) });
      onAgain();
    } catch (e) {
      onError(e instanceof ApiError ? e.body : null);
      setBusy(false);
    }
  }

  const select = "field cursor-pointer px-2 py-1.5 text-[13px]";
  return (
    <section className="mt-12 pb-24">
      <h2 className="heading">Change anything</h2>
      <p className="mt-4 text-[16px] text-neutral-200">Swap a clip, pick another transition or fix a word, then apply.</p>
      <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {plan.shots.map((s) => {
          const c = shots[s.i] ?? {};
          const k = c.option ?? s.option ?? 0;
          const many = s.options.length > 1;
          return (
            <div key={s.i} data-testid="shot" className={`bg-film ${shots[s.i] ? "ring-2 ring-go" : ""}`}>
              <div className="relative">
                <button className="block w-full" onClick={() => seek(s.start)} aria-label={`Play shot ${s.i + 1}`}>
                  <img src={api.shotUrl(job.id, s.i, k)} alt="" loading="lazy" className="aspect-video w-full bg-black object-cover" />
                </button>
                <span className="absolute left-2 top-2 bg-film px-1.5 py-0.5 text-xs tabular-nums text-go">
                  {s.i + 1} · {(s.end - s.start).toFixed(1)} s
                </span>
                {many && (
                  <button
                    className="absolute bottom-2 right-2 rounded-[3px] bg-film px-2.5 py-1 text-[13px] font-semibold text-white hover:bg-go hover:text-ink"
                    onClick={() => shot(s.i, { option: (k + 1) % s.options.length })}
                  >
                    Swap clip
                  </button>
                )}
              </div>
              <div className="space-y-2 p-3">
                {s.i > 0 && (
                  <Pick label="Arrives with">
                    <select className={select} value={(c.tr !== undefined ? c.tr : s.tr) ?? ""} onChange={(e) => shot(s.i, { tr: e.target.value || null })}>
                      <option value="">Plain cut</option>
                      {plan.transitions.map((t) => (
                        <option key={t} value={t}>
                          {TR[t] ?? t}
                        </option>
                      ))}
                    </select>
                  </Pick>
                )}
                <Pick label="Zoom">
                  <select className={select} value={c.zoom ?? s.zoom} onChange={(e) => shot(s.i, { zoom: e.target.value })}>
                    {ZOOM.map(([a, b]) => (
                      <option key={a} value={a}>
                        {b}
                      </option>
                    ))}
                  </select>
                </Pick>
                <Pick label="Effect">
                  <select className={select} value={(c.fx !== undefined ? c.fx : s.fx) ?? ""} onChange={(e) => shot(s.i, { fx: e.target.value || null })}>
                    <option value="">None</option>
                    {plan.effects.map((f) => (
                      <option key={f} value={f}>
                        {FX[f] ?? f}
                      </option>
                    ))}
                  </select>
                </Pick>
              </div>
            </div>
          );
        })}
      </div>

      {!!plan.words.length && (
        <>
          <h2 className="heading mt-12">Captions</h2>
          <ul className="mt-3 grid gap-2 md:grid-cols-2">
            {plan.words.map((w) => {
              const c = words[w.i] ?? {};
              return (
                <li key={w.i} className={`flex items-center gap-2 ${c.deleted ? "opacity-40" : ""}`}>
                  <button className="w-12 shrink-0 text-right text-xs tabular-nums text-neutral-400 hover:text-white" onClick={() => seek(w.start)}>
                    {w.start.toFixed(1)} s
                  </button>
                  <input aria-label={`Caption at ${w.start.toFixed(1)} seconds`} className="field py-1.5 text-[14px]" disabled={c.deleted} value={c.t ?? w.t} onChange={(e) => word(w.i, { t: e.target.value })} />
                  <select aria-label="Position" className={`${select} w-32 shrink-0`} disabled={c.deleted || w.behind} value={c.spot ?? ""} onChange={(e) => word(w.i, { spot: e.target.value === "" ? null : Number(e.target.value) })}>
                    <option value="">{w.behind ? "Behind you" : "Where it is"}</option>
                    {SPOT.map((p, k) => (
                      <option key={p} value={k}>
                        {p}
                      </option>
                    ))}
                  </select>
                  <button className="shrink-0 px-1 text-[13px] text-neutral-400 hover:text-red-300" onClick={() => word(w.i, { deleted: !c.deleted })}>
                    {c.deleted ? "Keep" : "Delete"}
                  </button>
                </li>
              );
            })}
          </ul>
        </>
      )}

      {n > 0 && (
        <div className="fixed inset-x-0 bottom-0 z-20 bg-film px-5 lg:px-12 py-3">
          <div className="flex items-center justify-end gap-3">
            <span className="mr-auto text-[14px] text-neutral-300">
              {n} {n === 1 ? "change" : "changes"}
            </span>
            <button className="btn" onClick={() => (setShots({}), setWords({}))}>
              Undo all
            </button>
            <button data-testid="apply" className="btn-primary" disabled={busy} onClick={apply}>
              Apply changes
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

function Pick({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="grid grid-cols-[82px_1fr] items-center gap-2 text-[13px] text-neutral-400">
      {label}
      {children}
    </label>
  );
}
