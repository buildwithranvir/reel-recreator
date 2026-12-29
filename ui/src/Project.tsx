import { useCallback, useEffect, useMemo, useState } from "react";
import {
  api,
  netError,
  type ApiErrorBody,
  type Clip,
  type Goes,
  type Job,
  type Plan,
  type ReelText,
  type ShotChange,
  type ShotListData,
  type ShotRow,
  type Ways,
  type WordChange,
} from "./api";
import { Ask as AskDone, type Answer } from "./editor/Done";
import Problem from "./components/Problem";
import ReportCard from "./components/ReportCard";
import Top from "./components/Top";
import {
  Ask,
  ClipCards,
  Library,
  Pieces,
  ShotPanel,
  Texts,
  WaysPanel,
  WordPanel,
} from "./panels";
import { usePlayer } from "./player";
import Timeline, { type Bit, type Picked } from "./Timeline";

export type Step = "reel" | "clips" | "edit";
const STEPS: [Step, string][] = [
  ["reel", "Separated"],
  ["clips", "Add clips"],
  ["edit", "Your edit"],
];
const GROUND: Record<Step, string> = {
  reel: "bg-ink text-white",
  clips: "bg-sun",
  edit: "bg-white",
};
/** A shot shows the reel's own clip, or whichever of yours fits. Anything else is the name of a clip. */
const REEL = "reel";
const MINE = "mine";
const saved = (key: string): Record<string, string> => {
  try {
    return JSON.parse(localStorage.getItem(key) ?? "{}");
  } catch {
    return {};
  }
};

/** One reel, step by step: taken apart, clips added, edited. */
export default function Project({
  id,
  step,
  down,
  onJobs,
}: {
  id: string;
  step: Step | null;
  down: boolean;
  onJobs: () => void;
}) {
  const [job, setJob] = useState<Job | null>(null);
  const [list, setList] = useState<ShotListData | null>(null);
  const [clips, setClips] = useState<Clip[]>([]);
  const [library, setLibrary] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const [run, setRun] = useState(0);
  const key = `reelforge.assign.${id}`;
  const [mine, setMine] = useState(() => saved(key));
  const [ways, setWays] = useState<Partial<Ways>>({}); // what you set here; the rest stays as in the reel
  const [texts, setTexts] = useState<ReelText[] | null>(null);
  const [said, setSaid] = useState(false); // the texts were changed here

  useEffect(() => {
    let alive = true;
    const get = () =>
      api
        .job(id)
        .then((j) => alive && setJob(j))
        .catch((e) => alive && setErr(netError(e)));
    get();
    const es = new EventSource(api.eventsUrl(id));
    es.addEventListener("state", (e) => {
      const s = JSON.parse((e as MessageEvent).data);
      setJob(
        (j) =>
          j && {
            ...j,
            status: s.status,
            stages: s.stages,
            error: s.error,
            progress: s.progress,
          },
      );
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
  const read = !!job && (!study || ["done", "skipped"].includes(job.stages.texts?.status ?? "")); // whose shots they are, and what stands on them
  const now: Step = step ?? (study || !job ? "reel" : "edit");

  const load = useCallback(
    () =>
      Promise.all([
        api.clips().then(setClips),
        apart ? api.shotList(id).then(setList) : null,
        read ? api.texts(id).then(setTexts) : null,
      ]).catch((e) => setErr(netError(e))),
    [id, apart, read],
  );
  useEffect(() => {
    load();
  }, [load]);

  const clipOf = useCallback(
    (r: ShotRow) =>
      mine[r.id] === REEL || (mine[r.id] === undefined && r.reel)
        ? REEL
        : mine[r.id] === MINE
        ? r.clip
        : mine[r.id] !== undefined
        ? clips.some((c) => c.id === mine[r.id])
          ? mine[r.id]
          : null
        : r.clip,
    [mine, clips],
  );
  const todo = list?.rows.filter((r) => !clipOf(r) && !r.quick).length ?? 0;

  /** Do something; again: the project starts working on it. */
  const act = useCallback(
    async (fn: () => Promise<unknown>, again = false) => {
      setErr(null);
      setBusy(true);
      try {
        await fn();
        if (again) {
          await api.job(id).then(setJob);
          setRun((n) => n + 1);
        }
        setBusy(false);
        return true;
      } catch (e) {
        setErr(netError(e));
        setBusy(false);
        return false;
      }
    },
    [id],
  );
  async function make() {
    const assign: Record<string, string[]> = {};
    for (const r of list?.rows ?? []) {
      const c = clipOf(r);
      if (mine[r.id] !== undefined) assign[r.id] = [c ?? MINE];
      else if (c && c !== REEL && list?.kind.style === "song") assign[r.id] = [c];
    }
    const was = list?.chosen;
    if (
      await act(async () => {
        if (said && texts) await api.saveTexts(id, texts.filter((x) => x.t.trim()));
        await api.startEdit(id, { assign, captions: null, effects: null, sound: "", ...(was && Object.fromEntries(Object.entries(was).filter(([, v]) => v !== null))), ...ways });
      }, true)
    )
      window.location.hash = `/project/${id}/edit`;
  }

  const dark = now === "reel";
  return (
    <div
      className={`flex min-h-full flex-col ${GROUND[now]} ${now === "edit" ? "lg:h-full" : ""}`}
    >
      <Top tone={dark ? "dark" : "light"}>
        <ol className="flex flex-wrap items-center gap-x-1 gap-y-1 max-sm:order-4 max-sm:basis-full max-sm:gap-x-0 max-sm:text-[15px] lg:ml-auto">
          {STEPS.map(([k, label], i) => (
            <li key={k}>
              <a
                href={`#/project/${id}/${k}`}
                data-testid={`step-${k}`}
                aria-current={now === k ? "step" : undefined}
                className={`flex items-center gap-2 rounded-full py-1 pl-1 pr-3.5 font-semibold max-sm:gap-1.5 max-sm:pr-2.5 ${now === k ? (dark ? "bg-white text-ink" : "bg-ink text-white") : "hover:underline underline-offset-4"}`}
              >
                <span
                  className={`grid h-7 w-7 place-items-center rounded-full text-[14px] tabular-nums ${now === k ? (dark ? "bg-ink text-white" : "bg-white text-ink") : dark ? "bg-white/20" : "bg-ink/12"}`}
                >
                  {i + 2}
                </span>
                {label}
              </a>
            </li>
          ))}
        </ol>
      </Top>
      {down && (
        <Problem
          error={{
            code: "",
            message: "Reel Recreator has stopped.",
            fix: "Double-click its icon on your desktop to start it again.",
          }}
        />
      )}
      <Problem error={err} onClose={() => setErr(null)} />
      {job &&
        !active &&
        (job.status === "failed" || job.status === "cancelled") && (
          <div className="flex flex-wrap items-center gap-4 bg-coral px-5 py-3 text-ink lg:px-10">
            <p className="min-w-0 flex-1">
              <b className="font-semibold">
                {job.status === "failed"
                  ? (job.error?.message ?? "Something stopped it.")
                  : "You stopped this."}
              </b>{" "}
              {job.error?.fix}
            </p>
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => act(() => api.retry(id), true)}
            >
              Carry on
            </button>
          </div>
        )}
      {job && active && (
        <Working
          job={job}
          dark={dark}
          onStop={() => act(() => api.cancel(id))}
        />
      )}

      {!job ? null : now === "reel" ? (
        <main className="px-5 pb-16 pt-4 lg:px-10">
          <div className="flex flex-wrap items-center justify-between gap-5">
            <h1 className="display huge">
              {apart ? "Your reel, separated" : "Taking it apart"}
            </h1>
            {list && (
              <a
                href={`#/project/${id}/clips`}
                data-testid="next"
                className="btn-main bg-sun text-ink hover:bg-white"
              >
                Next: add clips
              </a>
            )}
          </div>
          <Pieces
            job={job}
            list={list}
            onError={setErr}
            onChange={() => setRun((n) => n + 1)}
          />
        </main>
      ) : now === "clips" ? (
        <main className="flex-1 px-5 pb-32 pt-4 lg:px-10">
          <h1 className="display huge" data-testid="need">
            {!list
              ? "Counting the clips you need"
              : todo
                ? `You need ${todo} more ${todo === 1 ? "clip" : "clips"}`
                : "You have every clip"}
          </h1>
          {list && (
            <>
              <p className="mt-4 max-w-[62ch] text-[18px]">
                {todo
                  ? "Film these on your phone and add them here. You can skip any. It fills the gaps with clips you already have."
                  : "It’s ready to edit."}
              </p>
              <ClipCards
                job={job}
                rows={list.rows}
                clips={clips}
                clipOf={clipOf}
                onPick={(row, c) =>
                  setMine((m) => {
                    const n = { ...m, [row]: c };
                    localStorage.setItem(key, JSON.stringify(n));
                    return n;
                  })
                }
                onAdded={load}
                onError={setErr}
              />
              <button
                type="button"
                className="link mt-6"
                onClick={() => setLibrary(true)}
              >
                See all my clips ({clips.length})
              </button>
              <div className="mt-10 grid items-start gap-4 lg:grid-cols-2">
                <section className="rounded-3xl bg-white p-6" data-testid="texts">
                  <h2 className="title">Text and pictures on the screen</h2>
                  {texts ? (
                    <Texts
                      of={id}
                      texts={texts}
                      empty="This reel has none. You can add your own."
                      onChange={(t) => (setTexts(t), setSaid(true))}
                    />
                  ) : (
                    <p className="mt-2 text-soft">Reading it now…</p>
                  )}
                  {!!list.left?.length && <p className="mt-4 text-soft">Not copied, because it moves: {list.left.join(", ")}. The Editor can copy that.</p>}
                </section>
                {list.kind.style && (
                  <WaysPanel
                    kind={list.kind}
                    ways={{ ...list.chosen, ...ways }}
                    onChange={(w) => setWays((o) => ({ ...o, ...w }))}
                  />
                )}
              </div>
              <div className="fixed inset-x-0 bottom-0 z-20 flex flex-wrap items-center justify-end gap-x-5 gap-y-2 bg-sun px-5 py-4 lg:px-10">
                <span>
                  {active
                    ? study
                      ? "Still reading the reel…"
                      : "Already editing…"
                    : !clips.length
                      ? "Add at least one clip."
                      : ""}
                </span>
                <button
                  type="button"
                  data-testid="make"
                  className="btn-main"
                  disabled={
                    busy ||
                    active ||
                    !clips.length ||
                    (study && job.status !== "done")
                  }
                  onClick={make}
                >
                  {job.edited ? "Make it again" : "Make my edit"}
                </button>
              </div>
            </>
          )}
        </main>
      ) : study || (!job.edited && !active) ? (
        <main className="px-5 pt-4 lg:px-10">
          <h1 className="display huge">No edit yet</h1>
          <p className="mt-4 text-[18px]">
            Add your clips first, then press Make my edit.
          </p>
          <a className="btn-main mt-6" href={`#/project/${id}/clips`}>
            Add clips
          </a>
        </main>
      ) : job.edited ? (
        <Edit
          key={job.finished ?? 0}
          job={job}
          active={!!active}
          busy={busy}
          act={act}
          onError={setErr}
        />
      ) : (
        <main className="px-5 pt-4 lg:px-10">
          <h1 className="display huge">Making your edit</h1>
          <p className="mt-4 max-w-[56ch] text-[18px]">
            Your clips go where the creator is seen, and everything else follows
            the reel. This takes a minute or two.
          </p>
        </main>
      )}
      {library && (
        <Library
          clips={clips}
          onClose={() => setLibrary(false)}
          onChanged={load}
          onError={setErr}
        />
      )}
    </div>
  );
}

function Working({
  job,
  dark,
  onStop,
}: {
  job: Job;
  dark: boolean;
  onStop: () => void;
}) {
  const steps = job.labels ?? [];
  const at = steps.findIndex((s) => job.stages[s.key]?.status === "running");
  const p = at >= 0 ? job.progress?.[steps[at].key] : undefined;
  const value = steps.length
    ? (Math.max(0, at) + (p?.progress ?? 0)) / steps.length
    : 0;
  return (
    <div
      data-testid="progress"
      aria-live="polite"
      className="flex flex-wrap items-center gap-x-5 gap-y-2 px-5 pb-3 lg:px-10"
    >
      <span className="font-semibold">
        {job.status === "queued"
          ? "Waiting to start…"
          : `${at >= 0 ? steps[at].label : "Starting"}…`}
      </span>
      <div
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(value * 100)}
        className={`h-2.5 min-w-[180px] flex-1 overflow-hidden rounded-full ${dark ? "bg-white/20" : "bg-ink/15"}`}
      >
        <div
          className={`h-full origin-left rounded-full transition-transform duration-500 ${dark ? "bg-sun" : "bg-ink"}`}
          style={{ transform: `scaleX(${Math.max(0.02, value)})` }}
        />
      </div>
      <button type="button" className="link" onClick={onStop}>
        Stop
      </button>
    </div>
  );
}

interface EditProps {
  job: Job;
  active: boolean;
  busy: boolean;
  act: (fn: () => Promise<unknown>, again?: boolean) => Promise<boolean>;
  onError: (e: ApiErrorBody | null) => void;
}

/** The finished edit: watch it, write what to change, or click something on the timeline. */
function Edit({ job, active, busy, act, onError }: EditProps) {
  const id = job.id;
  const [plan, setPlan] = useState<Plan | null>(null);
  const [picked, setPicked] = useState<Picked>(null);
  const [shots, setShots] = useState<Record<number, ShotChange>>({});
  const [words, setWords] = useState<Record<number, WordChange>>({});
  const [original, setOriginal] = useState(false);
  const [note, setNote] = useState("");
  const [called, setCalled] = useState<string | null>(null);
  const [goes, setGoes] = useState<Goes | null>(null);
  function finish(y: Answer) {
    setGoes(null);
    act(async () => {
      document.querySelectorAll("video").forEach((v) => { v.pause(); v.removeAttribute("src"); v.load(); }); // a film that plays cannot be deleted
      await api.jobDone(id, { ...y, name: called ?? "" });
      location.hash = "#/";
    });
  }

  useEffect(() => {
    api
      .plan(id)
      .then(setPlan)
      .catch((e) => onError(netError(e)));
  }, [id, job.finished, onError]);

  const duration = plan?.shots.at(-1)?.end ?? 0;
  const player = usePlayer(duration);
  const lane = useMemo<Bit[]>(
    () =>
      plan?.shots.map((s) => ({
        i: s.i,
        start: s.start,
        end: s.end,
        on: true,
        changed: !!shots[s.i],
        img: api.shotUrl(id, s.i, shots[s.i]?.option ?? s.option ?? 0),
      })) ?? [],
    [plan, shots, id],
  );
  const text = useMemo<Bit[]>(
    () =>
      [...(plan?.words ?? [])]
        .sort((a, b) => a.start - b.start)
        .map((w, k, all) => ({
          i: w.i,
          start: w.start,
          end: Math.max(
            w.start + 0.03,
            Math.min(w.end, all[k + 1]?.start ?? w.end),
          ),
          text: words[w.i]?.t ?? w.t,
          changed: !!words[w.i],
          gone: words[w.i]?.deleted,
        })),
    [plan, words],
  );
  const [texts, setTexts] = useState<ReelText[] | null>(null); // the changed ones, not in the video yet
  const changes = Object.keys(shots).length + Object.keys(words).length + (texts ? 1 : 0);
  useEffect(() => {
    const stop = (e: BeforeUnloadEvent) => e.preventDefault();
    if (changes) window.addEventListener("beforeunload", stop);
    return () => window.removeEventListener("beforeunload", stop);
  }, [changes]);

  const shot =
    picked?.kind === "shot"
      ? plan?.shots.find((s) => s.i === picked.i)
      : undefined;
  const word =
    picked?.kind === "word"
      ? plan?.words.find((w) => w.i === picked.i)
      : undefined;
  const fixed = plan?.marks?.fixed ?? 0;
  const [report, setReport] = useState(false);
  const loadReport = useCallback(() => api.jobJudge(id), [id, job.finished]); // eslint-disable-line react-hooks/exhaustive-deps
  const reportError = useCallback((e: ApiErrorBody) => onError(e), [onError]);

  return (
    <main className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)] lg:grid-cols-[minmax(0,1fr)_400px] lg:grid-rows-[minmax(0,1fr)_auto]">
      <section
        aria-label="Video"
        className="flex h-[50vh] min-h-[260px] flex-col bg-black lg:h-auto"
      >
        <div className="relative min-h-0 flex-1">
          <video
            ref={player.video}
            src={`${api.previewUrl(id, original ? "source" : "final")}?v=${original ? 0 : job.finished}`}
            data-testid="video"
            playsInline
            preload="auto"
            onClick={player.toggle}
            className="absolute inset-0 h-full w-full object-contain"
          />
        </div>
        <div className="flex h-14 shrink-0 items-center gap-4 px-5 text-white">
          <button
            ref={player.button}
            type="button"
            onClick={player.toggle}
            className="w-14 text-left font-semibold hover:underline underline-offset-4"
          >
            Play
          </button>
          <span ref={player.clock} className="tabular-nums text-white/75" />
          <span
            role="group"
            aria-label="Show"
            className="ml-auto flex rounded-full bg-white/15 p-1"
          >
            {[false, true].map((o) => (
              <button
                key={String(o)}
                type="button"
                aria-pressed={original === o}
                onClick={() => setOriginal(o)}
                className={`h-8 rounded-full px-3.5 text-[15px] font-semibold ${original === o ? "bg-white text-ink" : "text-white"}`}
              >
                {o ? "Original" : "Yours"}
              </button>
            ))}
          </span>
        </div>
      </section>

      <section
        aria-label="Timeline"
        className="bg-wash px-5 pb-5 pt-1.5 lg:col-span-2 lg:row-start-2 lg:px-10"
      >
        <Timeline
          shots={lane}
          words={text}
          duration={duration}
          picked={picked}
          onPick={setPicked}
          player={player}
        />
      </section>

      <aside
        aria-label="Changes"
        className="min-h-0 px-5 py-5 lg:col-start-2 lg:row-start-1 lg:overflow-y-auto lg:px-6"
      >
        {changes > 0 && (
          <div className="mb-5 flex gap-2">
            <button
              type="button"
              data-testid="apply"
              className="btn-main h-11 flex-1 px-4 text-[16px]"
              disabled={busy || active}
              onClick={() =>
                act(
                  () =>
                    api.savePlan(id, {
                      shots: Object.values(shots),
                      words: Object.values(words),
                      ...(texts && { texts: texts.filter((x) => x.t.trim()) }),
                    }),
                  true,
                )
              }
            >
              Apply {changes} {changes === 1 ? "change" : "changes"}
            </button>
            <button
              type="button"
              className="btn h-11"
              onClick={() => (setShots({}), setWords({}), setTexts(null))}
            >
              Undo
            </button>
          </div>
        )}
        {plan && shot ? (
          <ShotPanel
            job={job}
            plan={plan}
            shot={shot}
            change={shots[shot.i] ?? {}}
            onChange={(c) =>
              setShots((s) => ({
                ...s,
                [shot.i]: { ...s[shot.i], ...c, i: shot.i },
              }))
            }
            onDone={() => setPicked(null)}
          />
        ) : word ? (
          <WordPanel
            word={word}
            change={words[word.i] ?? {}}
            onChange={(c) =>
              setWords((w) => ({
                ...w,
                [word.i]: { ...w[word.i], ...c, i: word.i },
              }))
            }
            onDone={() => setPicked(null)}
          />
        ) : (
          <>
            {plan?.has && plan.has.length > 0 && (
              <ul
                className="mb-5 flex flex-wrap gap-1.5"
                aria-label="What is in this edit"
                data-testid="has"
              >
                {plan.has.map((h) => (
                  <li
                    key={h}
                    className="rounded-full bg-wash px-2.5 py-0.5 text-[14px]"
                  >
                    {h}
                  </li>
                ))}
              </ul>
            )}
            <Ask
              job={job}
              active={active}
              disabled={busy || changes > 0}
              onAgain={() => act(async () => undefined, true)}
              onUndo={plan?.undo ? () => act(() => api.undo(id), true) : undefined}
              onError={onError}
            />
            {plan && (
              <section className="mt-7 border-t-2 border-line pt-5" data-testid="edit-texts">
                <h2 className="title">Text and pictures on the screen</h2>
                <Texts of={id} texts={texts ?? plan.texts} empty="There is none in this video." onChange={setTexts} />
              </section>
            )}
            <section className="mt-7 border-t-2 border-line pt-5">
              <h2 className="title">Next to the reel</h2>
              <p className="mt-1 text-[15px] text-soft">
                Every difference from the reel: cuts, captions, size, letters,
                colour.
              </p>
              <button
                type="button"
                data-testid="show-report"
                className="btn mt-3"
                disabled={active}
                onClick={() => setReport(!report)}
              >
                {report ? "Hide the report card" : "Show the report card"}
              </button>
              {report && (
                <div className="mt-4">
                  <ReportCard
                    load={loadReport}
                    still={(side, ms) => api.jobStill(id, side, ms)}
                    onError={reportError}
                  />
                </div>
              )}
            </section>
            <section className="mt-7 border-t-2 border-line pt-5">
              <h2 className="title">Happy with it?</h2>
              <label className="mt-3 block text-soft" htmlFor="reel-name">Name of the reel</label>
              <input id="reel-name" className="field mt-1 w-full" maxLength={60} value={called ?? job.title ?? ""} onChange={(e) => setCalled(e.target.value)} />
              <div className="mt-3 flex flex-wrap gap-2">
                <button
                  type="button"
                  className="btn"
                  disabled={busy || active}
                  onClick={() =>
                    act(() => api.openCapcut(id)).then(
                      (ok) => ok && setNote("Opening CapCut…"),
                    )
                  }
                >
                  Open in CapCut
                </button>
                <button
                  type="button"
                  className="btn"
                  disabled={busy || active}
                  onClick={() => act(() => api.saveFinished(id, called ?? job.title ?? "").then((r) => setNote(`“${r.name}” is on your desktop, in the folder Finished Reel.`)))}
                >
                  Save to Finished Reel
                </button>
              </div>
              <p role="status" className="mt-2 text-soft empty:hidden">
                {note}
              </p>
              <div className="mt-5 flex flex-wrap gap-2 border-t-2 border-line pt-5">
                <button type="button" className="btn" disabled={busy || active} data-testid="reel-done" onClick={() => act(() => api.jobGoes(id).then(setGoes))}>
                  This project is done
                </button>
                <a className="btn" href="#/">Make a new reel</a>
              </div>
              <p className="mt-2 text-soft">Done deletes its files and frees the room. What the tool learned stays.</p>
              {goes && <AskDone v={{ name: called || job.title || "This reel" }} x={goes} close={() => setGoes(null)} go={finish} />}
              {fixed > 0 && (
                <p className="mt-4 text-soft">
                  It checked its own work and fixed {fixed}{" "}
                  {fixed === 1 ? "mistake" : "mistakes"} first.
                </p>
              )}
            </section>
          </>
        )}
      </aside>
    </main>
  );
}
