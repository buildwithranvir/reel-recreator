import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  netError,
  type ApiErrorBody,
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
import Top from "./components/Top";

const STATE: Record<string, string> = {
  waiting: "Waiting",
  done: "Practised",
  failed: "Could not be read",
};

/** Train the model: reels and clips go in, it practises by itself. */
export default function Train() {
  const [t, setT] = useState<Training | null>(null);
  const [rules, setRules] = useState<Rule[]>([]);
  const [err, setErr] = useState<ApiErrorBody | null>(null);

  const load = useCallback(
    () =>
      Promise.all([
        api.training().then(setT),
        api.memory().then(setRules),
      ]).catch((e) => setErr(netError(e))),
    [],
  );
  useEffect(() => {
    load();
    const timer = window.setInterval(load, 2000);
    return () => window.clearInterval(timer);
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
  const shown = t?.reels.filter((r) => r.result) ?? [];
  const done = t?.reels.filter((r) => r.best != null) ?? [];

  return (
    <div className="min-h-full bg-coral">
      <Top tone="light" at="train" />
      <Problem error={err} onClose={() => setErr(null)} />
      <main className="px-5 pb-16 pt-6 lg:px-10">
        <h1 className="display huge">Train the model</h1>
        <p className="mt-4 max-w-[58ch] text-[18px]">
          Add reels you like. It recreates each one, finds its own mistakes,
          fixes them and tries again. You don’t have to press anything.
        </p>

        <div className="mt-8 grid gap-4 lg:grid-cols-[1fr_1fr]">
          <Drop
            title="Reels to learn from"
            hint={t ? `${t.reels.length} added` : ""}
            testid="train-reels"
            onFiles={(f) => add(f, "reels")}
          />
          <Drop
            title="Your raw clips"
            hint={t ? `${t.clips} added` : ""}
            testid="train-clips"
            onFiles={(f) => add(f, "clips")}
          />
        </div>
        <Links t={t} onAdded={load} onError={setErr} />

        {t && (
          <section
            aria-live="polite"
            data-testid="train-status"
            className="mt-4 rounded-3xl bg-ink p-6 text-white"
          >
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="min-w-0">
                <h2 className="display text-[28px]">
                  {t.status === "training"
                    ? "Training now"
                    : t.status === "paused"
                      ? "Paused"
                      : t.status === "waiting"
                        ? "Starting soon"
                        : t.reels.length
                          ? "All caught up"
                          : "Nothing to learn yet"}
                </h2>
                <p className="mt-1 truncate text-white/80">
                  {t.now
                    ? `${t.now.reel.replace(/\.[^.]+$/, "")}. ${t.now.text}`
                    : t.status === "paused"
                      ? "It won’t practise until you resume."
                      : t.status === "waiting"
                        ? "It starts as soon as your own edits are done."
                        : !t.reels.length
                          ? "Add a reel above and it starts by itself."
                          : !t.clips
                            ? "Add some of your clips too."
                            : "It has got all it can from these reels. Add more to keep it improving."}
                </p>
              </div>
              {t.reels.length > 0 && (
                <button
                  type="button"
                  className="btn hover:bg-white/15"
                  onClick={() => act(api.pauseTraining(t.status !== "paused"))}
                >
                  {t.status === "paused" ? "Resume" : "Pause"}
                </button>
              )}
            </div>
            {t.now && (
              <div className="mt-4 h-2 overflow-hidden rounded-full bg-white/20">
                <div
                  className="h-full origin-left rounded-full bg-sun transition-transform duration-500"
                  style={{ transform: `scaleX(${Math.max(0.02, t.now.part)})` }}
                />
              </div>
            )}
          </section>
        )}

        {t && (t.week.rounds > 0 || t.film.length > 0) && (
          <div className="mt-4 grid items-start gap-4 lg:grid-cols-2">
            {t.week.rounds > 0 && (
              <section
                data-testid="week"
                className="rounded-3xl bg-ink p-6 text-white"
              >
                <h2 className="title">This week</h2>
                <dl className="mt-4 grid grid-cols-3 gap-4">
                  <Num n={t.week.rounds} label="practice runs" />
                  <Num n={t.week.reels} label="reels" />
                  <Num n={`+${t.week.gain}`} label="points per run" />
                  {t.week.avg != null && (
                    <Num
                      n={Math.round(t.week.avg)}
                      label={
                        t.week.was != null && t.week.was !== t.week.avg
                          ? `average score, was ${Math.round(t.week.was)}`
                          : "average score"
                      }
                    />
                  )}
                  <Num n={t.week.lessons} label="things learned" />
                  <Num
                    n={`${t.week.liked}/${t.week.liked + t.week.disliked}`}
                    label="edits you liked"
                  />
                </dl>
              </section>
            )}
            {t.film.length > 0 && (
              <section
                data-testid="film-next"
                className="rounded-3xl bg-sun p-6"
              >
                <h2 className="title">Film these next</h2>
                <p className="mt-1 text-[15px]">
                  The shots your clips are missing most. Each one makes many
                  edits better.
                </p>
                <ol className="mt-3 space-y-2.5">
                  {t.film.slice(0, 5).map((f) => (
                    <li key={f.title}>
                      <b className="font-semibold">{f.title}</b>{" "}
                      <span className="text-[14px]">
                        · needed in {f.reels} {f.reels === 1 ? "reel" : "reels"}
                      </span>
                      <p className="text-[15px] leading-snug">{f.tip}</p>
                    </li>
                  ))}
                </ol>
              </section>
            )}
          </div>
        )}

        {t && t.reels.length > 0 && (
          <section
            data-testid="results"
            className="mt-4 rounded-3xl bg-white p-6"
          >
            <h2 className="title">What it made</h2>
            <p className="mt-1 text-soft">
              Its best edit of each reel with your clips, next to the reel.
            </p>
            <ul className="mt-4 grid gap-x-6 gap-y-8 xl:grid-cols-2">
              {shown.map((r) => (
                <li key={r.name} data-testid="result">
                  <h3 className="flex justify-between gap-3 font-semibold">
                    <span className="truncate">
                      {r.name.replace(/\.[^.]+$/, "")}
                    </span>
                    <span className="shrink-0 tabular-nums">
                      {Math.round(r.result!.score)} out of 100
                    </span>
                  </h3>
                  <div className="mt-2 grid grid-cols-2 gap-3">
                    <Clip
                      label="The reel"
                      src={api.trainingVideo(r.name, "reel")}
                    />
                    <Clip
                      label="Its edit"
                      src={api.trainingVideo(
                        r.name,
                        "result",
                        Math.round(r.result!.when),
                      )}
                    />
                  </div>
                  {r.result!.has && r.result!.has.length > 0 && (
                    <p className="mt-2 text-[14px] text-soft">
                      {r.result!.has.join(" · ")}
                    </p>
                  )}
                  <Judge
                    name={r.name}
                    verdict={r.verdict}
                    onDone={load}
                    onError={setErr}
                  />
                </li>
              ))}
            </ul>
            {shown.length < t.reels.length && (
              <p className="mt-4 text-soft">
                {shown.length
                  ? `${t.reels.length - shown.length} more to come. Each appears here when it’s done.`
                  : "The first one appears here when it’s done."}
              </p>
            )}
          </section>
        )}

        <div className="mt-4 grid items-start gap-4 lg:grid-cols-2">
          {t && t.reels.length > 0 && (
            <section className="rounded-3xl bg-white p-6">
              <h2 className="title">How it’s doing</h2>
              <p className="mt-1 text-soft">
                Its score out of 100: first try, then best. The score is its own
                check, not your opinion.
              </p>
              <ul className="mt-4 divide-y divide-line">
                {t.reels.map((r) => (
                  <li key={r.name} className="flex items-center gap-3 py-2.5">
                    <span className="min-w-0 flex-1 truncate font-medium">
                      {r.name.replace(/\.[^.]+$/, "")}
                    </span>
                    {r.best != null && r.first != null ? (
                      <span className="shrink-0 tabular-nums">
                        <span className="text-soft">
                          {Math.round(r.first)} to{" "}
                        </span>
                        <b className="text-[20px] font-semibold">
                          {Math.round(r.best)}
                        </b>
                      </span>
                    ) : (
                      <span className="shrink-0 text-soft">
                        {r.state === "now"
                          ? "Practising…"
                          : (STATE[r.state] ?? "Waiting")}
                      </span>
                    )}
                    {r.state !== "now" && (
                      <button
                        type="button"
                        className="shrink-0 text-[14px] text-soft hover:text-now"
                        aria-label={`Remove ${r.name}`}
                        onClick={() => act(api.removeTraining(r.name))}
                      >
                        Remove
                      </button>
                    )}
                  </li>
                ))}
              </ul>
              {done.some((r) => (r.parts?.match ?? 100) < 55) && (
                <p className="mt-3 rounded-xl bg-sun p-3 text-[15px]">
                  <b className="font-semibold">
                    Your clips are holding it back.
                  </b>{" "}
                  They don’t look much like these reels. New clips would raise
                  the score most.
                </p>
              )}
            </section>
          )}

          <section data-testid="memory" className="rounded-3xl bg-white p-6">
            <GoBack onDone={load} onError={setErr} />
            <h2 className="title">What it remembers</h2>
            {!rules.length && !t?.lessons.length && (
              <p className="mt-1 text-soft">
                Changes you ask for, and what it learns by itself, are kept
                here.
              </p>
            )}
            {rules.length > 0 && (
              <>
                <h3 className="mt-4 font-semibold">You told it</h3>
                <ul>
                  {rules.map((r) => (
                    <li
                      key={r.id}
                      className="flex justify-between gap-3 py-1.5"
                    >
                      {r.say}
                      <button
                        type="button"
                        className="text-[14px] text-soft hover:text-now"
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
                <h3 className="mt-4 font-semibold">It learned</h3>
                <ul>
                  {t.lessons.slice(0, 12).map((l, i) => (
                    <li key={i} className="py-1.5">
                      {l.text} <span className="text-soft">{l.reel}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}

function Num({ n, label }: { n: number | string; label: string }) {
  return (
    <div>
      <dt className="sr-only">{label}</dt>
      <dd className="display text-[34px] tabular-nums leading-none">{n}</dd>
      <dd className="mt-1 text-[14px] text-white/70">{label}</dd>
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
      <p className="mt-2 text-[15px]">
        {verdict.good
          ? "👍 You liked this. "
          : "👎 You didn’t like this. It practises this reel again first. "}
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
    <div className="mt-2">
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
    <section className="mt-4 rounded-3xl bg-white p-6">
      <h2 className="title" id="links-title">
        Or paste links
      </h2>
      <p className="mt-1 text-soft">
        Instagram, TikTok or YouTube Shorts. One per line, as many as you like.
        It downloads them and trains on them by itself.
      </p>
      <form
        className="mt-3 flex flex-col gap-2 sm:flex-row"
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim()) send();
        }}
      >
        <textarea
          aria-labelledby="links-title"
          data-testid="links"
          rows={2}
          spellCheck={false}
          className="field flex-1 resize-y"
          placeholder="https://www.instagram.com/reel/…"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <button
          type="submit"
          data-testid="links-add"
          className="btn-main h-12 shrink-0 sm:self-start"
          disabled={busy || !text.trim()}
        >
          {busy ? "Adding…" : "Add links"}
        </button>
      </form>
      {login !== null && (
        <label className="mt-3 flex items-start gap-2 text-[15px]">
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
            Use my browser’s login for reels that need one.{" "}
            <span className="text-soft">
              It borrows the login of Brave, Firefox, Edge or Chrome on this
              computer, only for downloading.
            </span>
          </span>
        </label>
      )}
      {items.length > 0 && (
        <ul className="mt-3 divide-y divide-line text-[15px]">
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
    </section>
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
    <details className="float-right ml-4 text-[14px]">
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

function Clip({ label, src }: { label: string; src: string }) {
  return (
    <figure className="min-w-0">
      <video
        src={`${src}#t=1`}
        controls
        playsInline
        preload="metadata"
        aria-label={label}
        className="aspect-video w-full rounded-xl bg-ink object-contain"
        onPlay={(e) =>
          document
            .querySelectorAll("video")
            .forEach((v) => v !== e.currentTarget && v.pause())
        }
      />
      <figcaption className="mt-1 text-[14px] text-soft">{label}</figcaption>
    </figure>
  );
}

function Drop({
  title,
  hint,
  testid,
  onFiles,
}: {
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
        className={`flex h-[190px] w-full flex-col items-start justify-between rounded-3xl p-6 text-left ${drag ? "bg-sun" : "bg-white hover:bg-sun"}`}
      >
        <span className="display text-[32px]">{title}</span>
        <span className="flex w-full items-end justify-between gap-3">
          <span className="font-semibold">
            {left
              ? `Adding ${left}…`
              : drag
                ? "Drop them"
                : "Drop videos here, or choose them"}
          </span>
          <span className="text-soft">{hint}</span>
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
