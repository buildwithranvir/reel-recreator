import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  netError,
  type ApiErrorBody,
  type Clip,
  type Director,
  type Rule,
  type Training,
} from "./api";

const PARTS: [string, string][] = [
  ["clips", "Clips"],
  ["text", "Captions"],
  ["transitions", "Transitions"],
  ["effects", "Effects"],
  ["zooms", "Zooms"],
];
const LINK_STATE: Record<string, string> = {
  waiting: "Waiting",
  getting: "Downloading…",
  done: "Added",
  failed: "Failed",
};
import Problem from "./components/Problem";
import Shell from "./components/Shell";
import { Library } from "./panels";
import ReportCard from "./components/ReportCard";
import Live from "./editor/Live";
import Loops, { type LoopItem } from "./editor/Loops";
import { Away, plain } from "./editor/bits";
import { EditorLearned, Team } from "./editor/TheAI";
import { steadily } from "./steady";

const STATE: Record<string, string> = {
  waiting: "Waiting",
  done: "Trained",
  failed: "Could not be read",
};

/** What is only sometimes interesting is one click away instead of filling the page. */
function Fold({ title, open, children }: { title: string; open?: boolean; children: React.ReactNode }) {
  return (
    <details className="fold border-t-2 border-line first:border-t-0" open={open}>
      <summary className="py-4 text-[18px]">{title}</summary>
      <div className="space-y-4 pb-6 pt-1">{children}</div>
    </details>
  );
}

/** Example reels go in at one place, and both tools train on them. */
export default function Train() {
  const [t, setT] = useState<Training | null>(null);
  const [d, setD] = useState<Director | null>(null);
  const [rules, setRules] = useState<Rule[]>([]);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const [clips, setClips] = useState<Clip[] | null>(null);
  const openLibrary = () =>
    api
      .clips()
      .then(setClips)
      .catch((e) => setErr(netError(e)));

  const load = useCallback(
    () =>
      Promise.all([
        api.training().then(setT),
        api.memory().then(setRules),
        api.director().then(setD),
      ]).catch((e) => setErr(netError(e))),
    [],
  );
  useEffect(() => {
    load();
    return steadily(load, 2500);
  }, [load]);

  async function add(files: File[], where: "reels" | "clips") {
    setErr(null);
    for (const f of files) {
      const fd = new FormData();
      fd.append("files", f);
      try {
        await (where === "reels" ? api.addTraining(fd) : api.addClips(fd));
      } catch (e) {
        setErr(netError(e));
      }
      await load();
    }
  }
  const act = (fn: Promise<unknown>) =>
    fn.then(load).catch((e) => setErr(netError(e)));
  const done = t?.reels.filter((r) => r.best != null) ?? [];
  const shown = t?.reels.filter((r) => r.result) ?? [];
  const sel = shown.find((r) => r.name === pick) ?? shown[0] ?? null;

  const all = t && d ? together(t, d) : [];
  const [now, old] = [all.filter((e) => !e.old), all.filter((e) => e.old)];
  const again = (ids: string[], loops: number | null) => {
    const L = all.filter((e) => ids.includes(e.id));
    const [names, videos] = [L.flatMap((e) => e.copier ?? []), L.flatMap((e) => e.video ?? [])];
    return Promise.all([names.length && api.trainAgain(names, loops), videos.length && api.learnAgain(videos, loops)]);
  };
  const away = (ids: string[]) => {
    const L = all.filter((e) => ids.includes(e.id));
    const videos = L.flatMap((e) => e.video ?? []);
    return api.putAway({ copier: L.flatMap((e) => e.copier ?? []), reels: videos, creators: videos });
  };
  const list = (L: typeof all) => <Loops of="reels" away={L === now ? away : undefined} act={act} go={again} L={L} />;

  const recreator = (
    <>
          {t && t.reels.length > 0 && (
            <Fold title={t.reels.length === 1 ? "1 reel and its edit" : `${t.reels.length} reels and their edits`}>
            {sel ? (
              <Viewer key={sel.name} r={sel} onDone={load} onError={setErr} />
            ) : (
              t &&
              t.reels.length > 0 && (
                <section
                  data-testid="results"
                  className="rounded-[18px] bg-wash p-5"
                >
                  <h2 className="title">Its edits appear here</h2>
                  <p className="mt-1 text-soft">
                    The first one is ready when it has trained on a reel, in
                    about fifteen minutes.
                  </p>
                </section>
              )
            )}

            {t && t.reels.length > 0 && (
              <section>
                <h2 className="sr-only">Every reel</h2>
                <ul className="grid gap-1 sm:grid-cols-2 2xl:grid-cols-3">
                  {t.reels.map((r) => {
                    const on = sel?.name === r.name;
                    return (
                      <li key={r.name} className="group relative">
                        <button
                          type="button"
                          disabled={!r.result}
                          aria-pressed={on}
                          onClick={() => setPick(r.name)}
                          className={`flex w-full items-center gap-3 rounded-2xl px-2 py-2 text-left ${on ? "bg-ink text-white" : r.result ? "hover:bg-wash" : ""}`}
                        >
                          <span className="relative shrink-0">
                            <img
                              src={api.trainingThumb(r.name)}
                              alt=""
                              width={44}
                              height={44}
                              loading="lazy"
                              className="h-11 w-11 rounded-xl bg-line object-cover"
                            />
                            <span className="absolute -bottom-0.5 -right-0.5 grid h-3.5 w-3.5 place-items-center rounded-full bg-white">
                              <Dot state={r.state} verdict={r.verdict?.good} />
                            </span>
                          </span>
                          <span className="min-w-0 flex-1 truncate font-medium">
                            {r.name.replace(/\.[^.]+$/, "")}
                          </span>
                          {r.best != null && r.first != null ? (
                            <span className="shrink-0 tabular-nums">
                              <span
                                className={on ? "text-white/60" : "text-soft"}
                              >
                                {Math.round(r.first)} to{" "}
                              </span>
                              <b className="font-semibold">
                                {Math.round(r.best)}
                              </b>
                            </span>
                          ) : (
                            <span
                              className={`shrink-0 text-[14px] ${on ? "text-white/70" : "text-soft"}`}
                            >
                              {r.state === "now"
                                ? "Training"
                                : (STATE[r.state] ?? "Waiting")}
                            </span>
                          )}
                        </button>
                        {r.state !== "now" && (
                          <button
                            type="button"
                            className="absolute -right-1 -top-1 hidden h-6 w-6 place-items-center rounded-full bg-white text-[13px] text-soft shadow ring-1 ring-line hover:text-now group-focus-within:grid group-hover:grid"
                            aria-label={`Remove ${r.name}`}
                            title="Remove from this page"
                            onClick={() =>
                              act(api.putAway({ copier: [r.name] }))
                            }
                          >
                            ×
                          </button>
                        )}
                      </li>
                    );
                  })}
                </ul>
                {done.some((r) => (r.parts?.match ?? 100) < 55) && (
                  <p className="mx-1 mt-3 rounded-2xl bg-wash p-3 text-[15px]">
                    <b className="font-semibold">
                      Your clips are holding it back.
                    </b>{" "}
                    They don’t look much like these reels: new clips would raise
                    the score most. See “Film these next”.
                  </p>
                )}
              </section>
            )}
            </Fold>
          )}
            {t && t.week.rounds > 0 && (
              <section className="border-t-2 border-line py-5">
                <h2 className="title">This week</h2>
                <dl className="mt-3 grid grid-cols-3 gap-3">
                  <Num n={t.week.rounds} label="training runs" />
                  <Num n={`+${t.week.gain}`} label="points a run" />
                  <Num n={t.week.lessons} label="things learned" />
                </dl>
                <p className="mt-3 text-[15px] text-soft">
                  {t.week.liked + t.week.disliked
                    ? `You liked ${t.week.liked} of the ${t.week.liked + t.week.disliked} edits you judged.`
                    : "Judge a few of its edits: your 👍 and 👎 teach it the most."}
                </p>
              </section>
            )}

          <div data-testid="memory">
            <Fold title="What it remembers">
              {!rules.length && !t?.lessons.length && (
                <p className="mt-1 text-soft">
                  Changes you ask for, and what it learns by itself, are kept
                  here.
                </p>
              )}
              {rules.length > 0 && (
                <>
                  <h3 className="mt-3 text-[15px] font-semibold">
                    You told it
                  </h3>
                  <ul>
                    {rules.map((r) => (
                      <li
                        key={r.id}
                        className="flex justify-between gap-3 py-1"
                      >
                        {r.say}
                        <button
                          type="button"
                          className="shrink-0 text-[14px] text-soft hover:text-now"
                          aria-label={`Forget: ${r.say}`}
                          onClick={() => act(api.forget(r.id))}
                        >
                          Forget
                        </button>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {!!t?.lessons.length && (
                <>
                  <h3 className="mt-3 text-[15px] font-semibold">Learned by itself</h3>
                  <ul className="text-[15px]">
                    {t.lessons.slice(0, 8).map((l, i) => (
                      <li key={i} className="py-1">
                        {l.text} <span className="text-soft">{l.reel}</span>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              <GoBack onDone={load} onError={setErr} />
            </Fold>
          </div>
    </>
  );
  return (
    <Shell at="train" title="Training" about="Put reels you love here. The Recreator and the Editor both train on them, on this laptop and for free. It stops by itself.">
      <Problem error={err} onClose={() => setErr(null)} className="mb-4 rounded-xl" />
      {clips && (
        <Library
          clips={clips}
          onChanged={() => Promise.all([openLibrary(), load()])}
          onClose={() => setClips(null)}
          onError={setErr}
        />
      )}
      <section className="mb-5 grid gap-x-10 gap-y-6 rounded-[26px] bg-white p-5 lg:grid-cols-2 lg:p-7" aria-label="Add example reels">
        <Drop big title="Drop example reels here" hint="Reels with text, with pictures, with graphics: all of them help. Long YouTube videos train the Editor only." testid="train-reels" onFiles={(f) => add(f, "reels")} />
        <Links t={t} onAdded={load} onError={setErr} />
      </section>
      <Live act={act} />
      <div className="rounded-[26px] bg-white p-5 lg:p-7">
        {now.length > 0 && (
          <section className="mb-7" aria-labelledby="examples-h">
            <h2 id="examples-h" className="display text-[26px]">Your example reels</h2>
            <p className="mb-6 mt-2 max-w-[68ch] text-soft">In one loop a tool makes the reel again by itself and compares. Marks go from 0 to 10.</p>
            {list(now)}
          </section>
        )}
        <Fold title="What the Recreator learned">{recreator}</Fold>
        {d?.learning && <Fold title="What the Editor learned"><EditorLearned l={d.learning} /></Fold>}
        <Fold title="The clips it trains with">
          <div className="grid gap-x-12 gap-y-6 lg:grid-cols-2">
            <div>
              <Drop title="Your clips" hint={t?.clips ? `${t.clips} so far` : "The Recreator cuts with them"} testid="train-clips" onFiles={(f) => add(f, "clips")} />
              <button type="button" data-testid="manage-clips" className="link mt-2 text-[15px]" onClick={openLibrary}>
                Manage my clips: favourites, never use, tags
              </button>
            </div>
            {t && t.film.length > 0 && (
              <section data-testid="film-next">
                <h2 className="title">Film these next</h2>
                <p className="mt-1 text-soft">The shots your clips are missing most.</p>
                <ol className="mt-3 space-y-3">
                  {t.film.slice(0, 3).map((f, i) => (
                    <li key={f.title} className="flex gap-3">
                      <span className="display grid h-7 w-7 shrink-0 place-items-center rounded-full bg-ink text-[15px] text-white">
                        {i + 1}
                      </span>
                      <div className="min-w-0">
                        <b className="font-semibold">{f.title}</b>
                        <span className="text-[14px]">
                          {" "}
                          in {f.reels} {f.reels === 1 ? "reel" : "reels"}
                        </span>
                        <p className="text-[15px] leading-snug">{f.tip}</p>
                      </div>
                    </li>
                  ))}
                </ol>
              </section>
            )}
          </div>
        </Fold>
        <Team />
        {old.length > 0 && <Away n={old.length} act={act}>{list(old)}</Away>}
      </div>
    </Shell>
  );
}

interface Example extends LoopItem {
  old: boolean;
  /** its name in the Recreator's training and its id in the Editor's */
  copier?: string;
  video?: string;
}

/** One line for each reel, whoever trains on it. */
function together(t: Training, d: Director): Example[] {
  const out = new Map<string, Example>();
  for (const r of t.reels)
    out.set(r.id ?? r.name, {
      id: r.id ?? r.name, name: r.name.replace(/\.[^.]+$/, ""), picture: api.trainingThumb(r.name), old: !!r.old, copier: r.name,
      who: [{ name: "Recreator", loops: r.loops ?? r.passes, want: r.want, finished: !!r.finished, mark: r.best == null ? null : r.best / 10, begun: r.begun == null ? null : r.begun / 10, note: r.error }],
    });
  for (const from of ["reels", "creators"] as const)
    for (const c of d[from]) {
      const who = { name: "Editor", loops: c.training?.loops ?? 0, want: c.training?.want, finished: !!c.training?.finished, mark: c.training?.mark ?? null, begun: c.training?.begun, note: c.missing ? "The file was moved or deleted" : c.problem,
        only: c.training?.finished && !c.training.moments ? "Learned its look, no graphics in it" : undefined };
      const e = out.get(c.id);
      if (e) {
        e.who.push(who);
        e.video = c.id;
        e.old &&= !!c.old;
      } else out.set(c.id, { id: c.id, name: c.title || plain(c.name), picture: c.ready && !c.missing ? api.directorThumb(from, c.id) : undefined, old: !!c.old, video: c.id, who: [who] });
    }
  return [...out.values()];
}

function Dot({ state, verdict }: { state: string; verdict?: boolean }) {
  const cls =
    state === "now"
      ? "bg-sun animate-pulse"
      : state === "failed"
        ? "bg-now"
        : verdict === true
          ? "bg-blue"
          : verdict === false
            ? "bg-coral"
            : state === "done"
              ? "bg-[#c4c6cf]"
              : "border-2 border-[#c4c6cf]";
  const label =
    state === "now"
      ? "training"
      : verdict === true
        ? "you liked it"
        : verdict === false
          ? "you didn’t like it"
          : state;
  return (
    <span
      className={`h-2.5 w-2.5 rounded-full ${cls}`}
      title={label}
      aria-label={label}
      role="img"
    />
  );
}

/** The reel and its edit side by side, played together. */
function Viewer({
  r,
  onDone,
  onError,
}: {
  r: Training["reels"][number];
  onDone: () => unknown;
  onError: (e: ApiErrorBody) => void;
}) {
  const a = useRef<HTMLVideoElement>(null);
  const b = useRef<HTMLVideoElement>(null);
  const [playing, setPlaying] = useState(false);
  const [report, setReport] = useState(false);
  const loadReport = useCallback(() => api.trainingJudge(r.name), [r.name]);
  const both = () =>
    [a.current, b.current].filter(Boolean) as HTMLVideoElement[];
  function toggle() {
    const v = both();
    if (playing) {
      v.forEach((x) => x.pause());
      setPlaying(false);
      return;
    }
    const at = v[0]?.currentTime ?? 0;
    v.forEach((x) => {
      x.currentTime = at >= (x.duration || 0) - 0.05 ? 0 : at;
      x.muted = x !== b.current; // the song once, from the edit
    });
    Promise.all(v.map((x) => x.play()))
      .then(() => setPlaying(true))
      .catch(() => setPlaying(false));
  }
  const res = r.result!;
  return (
    <section
      data-testid="results"
      className="rounded-[28px] bg-white p-4 sm:p-6"
    >
      <div data-testid="result">
        <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
          <div className="min-w-0">
            <h2 className="display truncate text-[30px]">
              {r.name.replace(/\.[^.]+$/, "")}
            </h2>
            {res.has && res.has.length > 0 && (
              <ul
                className="mt-2 flex flex-wrap gap-1.5"
                aria-label="What is in this edit"
              >
                {res.has.map((h) => (
                  <li
                    key={h}
                    className="rounded-full bg-wash px-2.5 py-0.5 text-[14px]"
                  >
                    {h}
                  </li>
                ))}
              </ul>
            )}
          </div>
          <p className="shrink-0 text-right tabular-nums">
            <span className="display text-[40px] leading-none">
              {Math.round(res.score)}
            </span>
            <span className="block text-[14px] text-soft">its own score</span>
          </p>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-3 sm:gap-4">
          {(
            [
              ["The reel", a, api.trainingVideo(r.name, "reel")],
              [
                "Its edit, with your clips",
                b,
                api.trainingVideo(r.name, "result", Math.round(res.when)),
              ],
            ] as const
          ).map(([label, ref, src]) => (
            <figure key={label} className="min-w-0">
              <video
                ref={ref}
                src={`${src}#t=0.5`}
                playsInline
                preload="metadata"
                aria-label={label}
                onClick={toggle}
                onEnded={() => setPlaying(false)}
                className="max-h-[62vh] w-full cursor-pointer rounded-2xl bg-ink object-contain"
              />
              <figcaption className="mt-1.5 text-[14px] text-soft">
                {label}
              </figcaption>
            </figure>
          ))}
        </div>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-4">
          <button
            type="button"
            data-testid="play-both"
            className="btn-main h-12"
            onClick={toggle}
          >
            {playing ? "Pause" : "Play both"}
          </button>
          <Judge
            name={r.name}
            verdict={r.verdict}
            onDone={onDone}
            onError={onError}
          />
        </div>
        <div className="mt-5 border-t border-line pt-4">
          <button
            type="button"
            data-testid="show-report"
            aria-expanded={report}
            className="link text-[16px]"
            onClick={() => setReport(!report)}
          >
            {report
              ? "Hide the report card"
              : "Report card: what is different from the reel"}
          </button>
          {report && (
            <div className="mt-4">
              <ReportCard
                load={loadReport}
                still={(side, ms) => api.trainingStill(r.name, side, ms)}
                onError={onError}
              />
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

function Num({ n, label }: { n: number | string; label: string }) {
  return (
    <div>
      <dt className="sr-only">{label}</dt>
      <dd className="display text-[30px] tabular-nums leading-none">{n}</dd>
      <dd className="mt-1 text-[14px] text-soft">{label}</dd>
    </div>
  );
}

/** 👍 or 👎 on its edit, and what was off. */
function Judge({
  name,
  verdict,
  onDone,
  onError,
}: {
  name: string;
  verdict: Training["reels"][number]["verdict"];
  onDone: () => unknown;
  onError: (e: ApiErrorBody) => void;
}) {
  const [down, setDown] = useState(false);
  const [parts, setParts] = useState<string[]>([]);
  const [said, setSaid] = useState<string[] | null>(null);
  const send = (good: boolean, p: string[]) =>
    api
      .judge(name, good, p)
      .then((x) => (setSaid(x.learned), setDown(false), onDone()))
      .catch((e) => onError(netError(e)));
  if (verdict && !down)
    return (
      <p className="max-w-[52ch] text-[15px]">
        {verdict.good
          ? "👍 You liked this. "
          : "👎 You didn’t like this. It trains on this reel again first. "}
        {said && said.length > 0 && (
          <span className="text-soft">{said.join(" ")} </span>
        )}
        <button
          type="button"
          className="link"
          onClick={() => (
            setDown(false),
            setSaid(null),
            onDone(),
            setParts([]),
            send(!verdict.good, [])
          )}
        >
          Change my mind
        </button>
      </p>
    );
  return (
    <div>
      <div className="flex items-center gap-2">
        <span className="text-[15px]">Is it good?</span>
        <button
          type="button"
          data-testid="like"
          className="rounded-full bg-wash px-3 py-1 text-[18px] hover:bg-sun"
          aria-label="Good"
          onClick={() => send(true, [])}
        >
          👍
        </button>
        <button
          type="button"
          data-testid="dislike"
          aria-pressed={down}
          className={`rounded-full px-3 py-1 text-[18px] ${down ? "bg-ink" : "bg-wash hover:bg-sun"}`}
          aria-label="Not good"
          onClick={() => setDown(!down)}
        >
          👎
        </button>
      </div>
      {down && (
        <div className="mt-2 rounded-2xl bg-wash p-3">
          <p className="text-[15px]">What was off? Pick any.</p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {PARTS.map(([k, label]) => (
              <button
                key={k}
                type="button"
                aria-pressed={parts.includes(k)}
                className={`rounded-full px-3 py-1 text-[14px] ${parts.includes(k) ? "bg-ink text-white" : "bg-white hover:bg-sun"}`}
                onClick={() =>
                  setParts(
                    parts.includes(k)
                      ? parts.filter((x) => x !== k)
                      : [...parts, k],
                  )
                }
              >
                {label}
              </button>
            ))}
          </div>
          <button
            type="button"
            data-testid="dislike-send"
            className="btn-main mt-3 h-10 text-[15px]"
            onClick={() => send(false, parts)}
          >
            Tell it
          </button>
        </div>
      )}
    </div>
  );
}

/** Reels from links: Instagram, TikTok, YouTube Shorts. */
function Links({
  t,
  onAdded,
  onError,
}: {
  t: Training | null;
  onAdded: () => unknown;
  onError: (e: ApiErrorBody) => void;
}) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [login, setLogin] = useState<boolean | null>(null);
  useEffect(() => {
    api
      .settings()
      .then((s) => setLogin(s.browser_login))
      .catch(() => setLogin(false));
  }, []);
  async function send() {
    setBusy(true);
    try {
      await api.addLinks(text);
      setText("");
      await onAdded();
    } catch (e) {
      onError(netError(e));
    }
    setBusy(false);
  }
  const items = t?.links ?? [];
  return (
    <div>
      <h2 className="title" id="links-title">
        Or paste links
      </h2>
      <p className="text-[14px] text-soft">
        Instagram, TikTok or YouTube, one per line. They are downloaded by
        themselves.
      </p>
      <form
        className="mt-2 flex flex-col gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim()) send();
        }}
      >
        <textarea
          aria-labelledby="links-title"
          data-testid="links"
          rows={3}
          spellCheck={false}
          className="field flex-1 resize-y"
          placeholder="https://www.instagram.com/reel/…"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <button
          type="submit"
          data-testid="links-add"
          className="btn-main h-11 text-[16px]"
          disabled={busy || !text.trim()}
        >
          {busy ? "Adding…" : "Add links"}
        </button>
      </form>
      {login !== null && (
        <label className="mt-3 flex items-start gap-2 text-[14px]">
          <input
            type="checkbox"
            className="mt-1"
            checked={login}
            onChange={(e) =>
              api
                .setSettings({ browser_login: e.target.checked })
                .then((s) => setLogin(s.browser_login))
                .catch((er) => onError(netError(er)))
            }
          />
          <span>
            Use my browser’s login to download{" "}
            <span className="text-soft">
              Some Instagram reels need it
            </span>
          </span>
        </label>
      )}
      {items.length > 0 && (
        <ul className="mt-2 divide-y divide-line text-[14px]">
          {items
            .slice(-8)
            .reverse()
            .map((i) => (
              <li key={i.url} className="flex gap-3 py-1.5">
                <span className="min-w-0 flex-1 truncate text-soft">
                  {i.url}
                </span>
                <span
                  className={`shrink-0 ${i.state === "failed" ? "text-now" : ""}`}
                  title={i.error ?? ""}
                >
                  {LINK_STATE[i.state]}
                  {i.error ? `: ${i.error}` : ""}
                </span>
              </li>
            ))}
        </ul>
      )}
    </div>
  );
}

/** Its memory as it was on an earlier day. */
function GoBack({
  onDone,
  onError,
}: {
  onDone: () => unknown;
  onError: (e: ApiErrorBody) => void;
}) {
  const [days, setDays] = useState<{ id: string; when: number }[]>([]);
  const [pick, setPick] = useState("");
  useEffect(() => {
    api
      .backups()
      .then((b) => setDays(b.days))
      .catch(() => setDays([]));
  }, []);
  if (!days.length) return null;
  async function back() {
    if (
      !pick ||
      !confirm(
        `Make it remember everything as it was on ${pick}? What it knows now is kept as a copy, so you can come back.`,
      )
    )
      return;
    try {
      await api.restore(pick);
      setDays((await api.backups()).days);
      await onDone();
    } catch (e) {
      onError(netError(e));
    }
  }
  return (
    <details className="mt-4 border-t border-line pt-3 text-[14px]">
      <summary className="cursor-pointer text-soft">
        Go back to an earlier day
      </summary>
      <div className="mt-2 flex gap-2">
        <select
          aria-label="Day"
          className="field h-9 py-0 text-[14px]"
          value={pick}
          onChange={(e) => setPick(e.target.value)}
        >
          <option value="">Choose…</option>
          {days.map((d) => (
            <option key={d.id} value={d.id}>
              {d.id}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="btn h-9"
          disabled={!pick}
          onClick={back}
        >
          Go back
        </button>
      </div>
    </details>
  );
}

function Drop({
  big,
  title,
  hint,
  testid,
  onFiles,
}: {
  /** the main thing to do on a page */
  big?: boolean;
  title: string;
  hint: string;
  testid: string;
  onFiles: (f: File[]) => Promise<void>;
}) {
  const [drag, setDrag] = useState(false);
  const [left, setLeft] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  async function take(files: FileList | null) {
    const list = Array.from(files ?? []);
    if (!list.length) return;
    setLeft(list.length);
    await onFiles(list);
    setLeft(0);
    if (input.current) input.current.value = "";
  }

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setDrag(true);
      }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDrag(false);
        take(e.dataTransfer.files);
      }}
    >
      <button
        type="button"
        disabled={left > 0}
        onClick={() => input.current?.click()}
        className={`flex w-full flex-col items-start justify-between gap-4 rounded-2xl border-2 text-left ${big ? "h-full min-h-[190px] p-6" : "min-h-[118px] border-dashed p-3.5"} ${drag ? "border-ink bg-sun" : big ? "border-transparent bg-sun hover:border-ink" : "border-ink/25 bg-wash hover:border-ink hover:bg-sun"}`}
      >
        <span className={`display ${big ? "text-[clamp(26px,2.6vw,36px)]" : "text-[22px]"}`}>{title}</span>
        <span className={`block ${big ? "text-[16px] leading-snug" : "text-[14px] leading-tight"}`}>
          <span className="block font-semibold">
            {left ? `Adding ${left}…` : drag ? "Let go to add them" : big ? "Or click to choose them" : "Drop or choose"}
          </span>
          <span className={big ? "" : "text-soft"}>{hint}</span>
        </span>
      </button>
      <input
        ref={input}
        data-testid={testid}
        type="file"
        multiple
        accept="video/*"
        className="hidden"
        aria-label={title}
        onChange={(e) => take(e.target.files)}
      />
    </div>
  );
}
