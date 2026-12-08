import { useCallback, useEffect, useMemo, useState } from "react";
import { api, netError, type ApiErrorBody, type Clip, type Job, type Plan, type ShotChange, type ShotListData, type ShotRow, type WordChange } from "./api";
import { go } from "./App";
import Logo from "./components/Logo";
import Problem from "./components/Problem";
import { Bar, ChangePanel, ClipsPanel, ExportPanel, Library } from "./panels";
import { usePlayer } from "./player";
import { open, stateOf } from "./Start";
import Timeline, { type Bit, type Picked } from "./Timeline";

type Tab = "clips" | "change" | "export";
const TABS: [Tab, string][] = [["clips", "Clips"], ["change", "Change"], ["export", "Export"]];
const saved = (key: string): Record<string, string> => {
  try {
    return JSON.parse(localStorage.getItem(key) ?? "{}");
  } catch {
    return {};
  }
};

/** The editor: the video, its timeline, and one panel. One button always does the next thing. */
export default function Editor({ id, jobs, down, onJobs }: { id: string; jobs: Job[]; down: boolean; onJobs: () => void }) {
  const [job, setJob] = useState<Job | null>(null);
  const [list, setList] = useState<ShotListData | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [clips, setClips] = useState<Clip[]>([]);
  const [tab, setTab] = useState<Tab | null>(null);
  const [picked, setPicked] = useState<Picked>(null);
  const [shots, setShots] = useState<Record<number, ShotChange>>({});
  const [words, setWords] = useState<Record<number, WordChange>>({});
  const [original, setOriginal] = useState(false);
  const [library, setLibrary] = useState(false);
  const [captions, setCaptions] = useState(true);
  const [effects, setEffects] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const [run, setRun] = useState(0);
  const key = `reelforge.assign.${id}`;
  const [mine, setMine] = useState(() => saved(key));

  // ---- what is known about the project
  useEffect(() => {
    let alive = true;
    const get = () => api.job(id).then((j) => alive && setJob(j)).catch((e) => alive && setErr(netError(e)));
    get();
    const es = new EventSource(api.eventsUrl(id));
    es.addEventListener("state", (e) => {
      const s = JSON.parse((e as MessageEvent).data);
      setJob((j) => j && { ...j, status: s.status, stages: s.stages, error: s.error, progress: s.progress });
    });
    es.addEventListener("end", () => {
      es.close();
      get();
      onJobs();
    });
    return () => {
      alive = false;
      es.close();
    };
  }, [id, run, onJobs]);

  const study = job?.phase === "study";
  const active = job?.status === "queued" || job?.status === "running";
  const apart = !!job && (!study || job.stages.study?.status === "done"); // the cuts are known
  const edited = !!job?.edited && !study && !(active && job.phase === "edit");
  const planned = edited && job?.status === "done";

  const loadClips = useCallback(() => Promise.all([api.clips().then(setClips), apart ? api.shotList(id).then(setList) : null]).catch((e) => setErr(netError(e))), [id, apart]);
  useEffect(() => {
    loadClips();
  }, [loadClips]);
  useEffect(() => {
    if (planned) api.plan(id).then(setPlan).catch((e) => setErr(netError(e)));
    else setPlan(null);
    setShots({});
    setWords({});
    setPicked(null);
  }, [id, planned, job?.finished]);

  // ---- the timeline
  const duration = plan?.shots.at(-1)?.end ?? list?.shots.at(-1)?.end ?? 0;
  const player = usePlayer(duration);
  const clipOf = useCallback((r: ShotRow) => (mine[r.id] !== undefined ? (clips.some((c) => c.id === mine[r.id]) ? mine[r.id] : null) : r.clip), [mine, clips]);
  const showMine = edited && !original;
  const lane = useMemo<Bit[]>(() => {
    if (plan && showMine) return plan.shots.map((s) => ({ i: s.i, start: s.start, end: s.end, on: true, changed: !!shots[s.i], img: api.shotUrl(id, s.i, shots[s.i]?.option ?? s.option ?? 0) }));
    return (list?.shots ?? []).map((s, i) => ({ i, ...s, on: edited || !!list!.rows.find((r) => r.shots.includes(i) && clipOf(r)), img: api.refUrl(id, Math.round(((s.start + s.end) / 2) * 1000)) }));
  }, [plan, list, shots, showMine, edited, clipOf, id]);
  const text = useMemo<Bit[]>(() => (plan && showMine ? [...plan.words].sort((a, b) => a.start - b.start).map((w, k, all) => ({ i: w.i, start: w.start, end: Math.max(w.start + 0.03, Math.min(w.end, all[k + 1]?.start ?? w.end)), text: words[w.i]?.t ?? w.t, changed: !!words[w.i], gone: words[w.i]?.deleted })) : []), [plan, words, showMine]);
  const pick = useCallback((p: Picked) => {
    setPicked(p);
    if (p) setTab((t) => (t === "clips" && !p ? t : "change"));
  }, []);

  useEffect(() => {
    const stop = (e: BeforeUnloadEvent) => e.preventDefault();
    if (Object.keys(shots).length + Object.keys(words).length) window.addEventListener("beforeunload", stop);
    return () => window.removeEventListener("beforeunload", stop);
  }, [shots, words]);

  // ---- the one button
  const changes = Object.keys(shots).length + Object.keys(words).length;
  const act = async (fn: () => Promise<unknown>, again = false) => {
    setErr(null);
    setBusy(true);
    try {
      await fn();
      if (again) {
        setTab(null);
        setRun((n) => n + 1);
        await api.job(id).then(setJob);
      }
    } catch (e) {
      setErr(netError(e));
    }
    setBusy(false);
  };
  const make = () => {
    const assign: Record<string, string[]> = {};
    for (const r of list?.rows ?? []) {
      const c = clipOf(r);
      if (c) assign[r.id] = [c];
    }
    return act(() => api.startEdit(id, { assign, captions, effects }), true);
  };
  const now = tab ?? (edited ? "change" : "clips");
  const main: { label: string; run?: () => void } = !job
    ? { label: "Loading…" }
    : active
      ? { label: study ? "Reading the reel…" : "Editing…" }
      : study && job.status !== "done"
        ? { label: "Make my edit" }
        : changes
          ? { label: `Apply ${changes} ${changes === 1 ? "change" : "changes"}`, run: () => act(() => api.savePlan(id, { shots: Object.values(shots), words: Object.values(words) }), true) }
          : !edited || job.status !== "done"
            ? { label: "Make my edit", run: clips.length ? make : undefined }
            : now === "clips"
              ? { label: "Make it again", run: make }
              : { label: "Open in CapCut", run: () => act(() => api.openCapcut(id)) };

  const steps = job?.labels ?? [];
  const at = steps.findIndex((s) => job?.stages[s.key]?.status === "running");
  const part = at >= 0 ? (job?.progress?.[steps[at].key]?.progress ?? 0) : 0;
  const src = job ? api.previewUrl(id, showMine ? "final" : "source") + `?v=${showMine ? job.finished : 0}` : undefined;
  const ready = job && (showMine || job.stages.import?.status === "done" || !study);

  return (
    <div className="flex min-h-full flex-col lg:h-full">
      <header className="flex min-h-16 shrink-0 flex-wrap items-center gap-x-4 gap-y-2 px-5 py-2.5">
        <a href="#/" aria-label="All projects" className="rounded-md">
          <Logo />
        </a>
        <Projects id={id} job={job} jobs={jobs} onError={setErr} />
        <div className="ml-auto flex items-center gap-2">
          {active && (
            <button type="button" className="btn h-10" onClick={() => act(() => api.cancel(id))}>
              Stop
            </button>
          )}
          {changes > 0 && !active && (
            <button type="button" className="btn h-10" onClick={() => (setShots({}), setWords({}))}>
              Undo
            </button>
          )}
          <button type="button" data-testid="main" className="btn-main" disabled={busy || !main.run} onClick={main.run}>
            {main.label}
          </button>
        </div>
      </header>
      {down && <Problem error={{ code: "", message: "ReelForge has stopped.", fix: "Double-click its icon on your desktop to start it again." }} />}
      <Problem error={err ?? (job?.status === "failed" ? job.error : null)} onClose={err ? () => setErr(null) : undefined} />

      <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)] lg:grid-cols-[minmax(0,1fr)_380px] lg:grid-rows-[minmax(0,1fr)_auto]">
        <section aria-label="Video" className="relative flex h-[48vh] min-h-[240px] flex-col bg-black lg:h-auto">
          <div className="relative min-h-0 flex-1">
            <video ref={player.video} src={ready ? src : undefined} data-testid="video" playsInline preload="auto" onClick={player.toggle} className="absolute inset-0 h-full w-full object-contain" />
          </div>
          <div className="flex h-12 shrink-0 items-center gap-4 px-5 text-white">
            <button ref={player.button} type="button" onClick={player.toggle} className="w-12 text-left font-semibold hover:text-white/75">
              Play
            </button>
            <span ref={player.clock} className="tabular-nums text-white/75" />
            {edited && (
              <span role="group" aria-label="Show" className="ml-auto flex rounded-lg bg-white/15 p-0.5">
                {[false, true].map((o) => (
                  <button key={String(o)} type="button" aria-pressed={original === o} onClick={() => (setOriginal(o), setPicked(null))} className={`h-8 rounded-[7px] px-3 text-[14px] font-medium ${original === o ? "bg-white text-ink" : "text-white"}`}>
                    {o ? "Original" : "My edit"}
                  </button>
                ))}
              </span>
            )}
          </div>
        </section>

        <section aria-label="Timeline" className="border-b border-line bg-wash px-5 pb-5 pt-1.5 lg:col-span-2 lg:row-start-2 lg:border-b-0 lg:border-t">
          {active && (
            <div data-testid="progress" aria-live="polite" className="py-3">
              <Bar value={steps.length ? (Math.max(0, at) + part) / steps.length : 0} />
              <p className="mt-2 text-soft">{job.status === "queued" ? "Waiting to start…" : `${at >= 0 ? steps[at].label : "Starting"}… You can leave this page.`}</p>
            </div>
          )}
          {!active && study && job.status !== "done" && <p className="py-4 text-soft">This reel wasn’t finished. Go to all projects and add it again.</p>}
          <Timeline shots={lane} words={text} duration={duration} picked={picked} onPick={pick} player={player} />
        </section>

        <aside aria-label="Panel" className="flex min-h-0 flex-col lg:col-start-2 lg:row-start-1 lg:border-l lg:border-line">
          <nav aria-label="Panel" className="flex shrink-0 gap-6 border-b border-line px-5">
            {TABS.map(([k, label]) => (
              <button key={k} type="button" data-testid={`tab-${k}`} aria-pressed={now === k} onClick={() => setTab(k)} className={`-mb-px border-b-2 py-3 font-medium ${now === k ? "border-ink" : "border-transparent text-soft hover:text-ink"}`}>
                {label}
              </button>
            ))}
          </nav>
          <div className="min-h-0 flex-1 px-5 py-5 lg:overflow-y-auto">
            {!job ? null : now === "clips" ? (
              <ClipsPanel
                job={job}
                list={list}
                clips={clips}
                clipOf={clipOf}
                onPick={(row, c) =>
                  setMine((m) => {
                    const n = { ...m, [row]: c };
                    localStorage.setItem(key, JSON.stringify(n));
                    return n;
                  })
                }
                onAdded={loadClips}
                onLibrary={() => setLibrary(true)}
                captions={captions}
                effects={effects}
                onCaptions={setCaptions}
                onEffects={setEffects}
                onError={setErr}
              />
            ) : now === "change" ? (
              <ChangePanel
                job={job}
                plan={plan}
                picked={showMine ? picked : null}
                shots={shots}
                words={words}
                onShot={(i, c) => setShots((s) => ({ ...s, [i]: { ...s[i], ...c, i } }))}
                onWord={(i, c) => setWords((w) => ({ ...w, [i]: { ...w[i], ...c, i } }))}
                onDone={() => setPicked(null)}
                onError={setErr}
              />
            ) : (
              <ExportPanel job={job} onChange={() => setRun((n) => n + 1)} onError={setErr} />
            )}
          </div>
        </aside>
      </div>
      {library && <Library clips={clips} onClose={() => setLibrary(false)} onChanged={loadClips} onError={setErr} />}
    </div>
  );
}

/** The project's name, and the way to the others. */
function Projects({ id, job, jobs, onError }: { id: string; job: Job | null; jobs: Job[]; onError: (e: ApiErrorBody) => void }) {
  const [show, setShow] = useState(false);
  return (
    <div className="relative min-w-0" onBlur={(e) => !e.currentTarget.contains(e.relatedTarget) && setShow(false)} onKeyDown={(e) => e.key === "Escape" && setShow(false)}>
      <button type="button" aria-expanded={show} onClick={() => setShow(!show)} className="flex h-10 max-w-[46vw] items-center gap-2 rounded-lg px-2 text-[17px] font-semibold hover:bg-wash">
        <span className="truncate">{job?.title || "Reel"}</span>
        <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <path d="m2.5 4.5 3.5 3.5 3.5-3.5" />
        </svg>
      </button>
      {show && (
        <div className="absolute left-0 top-11 z-40 max-h-[60vh] w-[300px] overflow-y-auto rounded-xl border border-line bg-white p-1.5 shadow-[0_12px_32px_rgb(20_21_26/0.16)]">
          <button type="button" className="block w-full rounded-lg px-3 py-2 text-left font-medium text-blue hover:bg-bluewash" onClick={() => go(null)}>
            Add a new reel
          </button>
          {jobs
            .filter((j) => j.id !== id)
            .map((j) => (
              <button key={j.id} type="button" className="block w-full rounded-lg px-3 py-2 text-left hover:bg-wash" onClick={() => open(j).catch((e) => onError(netError(e)))}>
                <span className="block truncate font-medium">{j.title || "Reel"}</span>
                <span className="block text-[14px] text-soft">{stateOf(j)}</span>
              </button>
            ))}
        </div>
      )}
    </div>
  );
}
