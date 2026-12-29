import { useEffect, useRef, useState } from "react";
import {
  api,
  netError,
  type ApiErrorBody,
  type Clip,
  type ClipPrefs,
  type Job,
  type Parts,
  type Plan,
  type ReelText,
  type ShotChange,
  type ShotListData,
  type ShotRow,
  type Ways,
  type Wish,
  type WordChange,
} from "./api";
import { Toggle } from "./components/Toggle";

type Fail = (e: ApiErrorBody | null) => void;
const hide = (e: React.SyntheticEvent<HTMLImageElement>) =>
  (e.currentTarget.style.visibility = "hidden");

// ------------------------------------------------------------------ the reel in pieces

const SOUND: Record<string, string> = { vocals: "Vocals", music: "Music" };

export function Pieces({
  job,
  list,
  onError,
  onChange,
}: {
  job: Job;
  list: ShotListData | null;
  onError: Fail;
  onChange: () => void;
}) {
  const [parts, setParts] = useState<Parts | null>(null);
  const video = useRef<HTMLVideoElement>(null);
  const ready = job.phase !== "study" || job.stages.import?.status === "done";
  const state = job.stages.ocr?.status ?? job.phase;
  useEffect(() => {
    if (list)
      api
        .parts(job.id)
        .then(setParts)
        .catch(() => undefined);
  }, [job.id, list, state, job.stages.stems?.status]);
  const jump = (t: number) => {
    const v = video.current;
    if (!v) return;
    v.currentTime = t + 0.02;
    v.play().catch(() => undefined);
  };
  const sounds = parts?.sounds.filter((k) => SOUND[k]) ?? [];

  return (
    <div className="mt-7 grid items-start gap-8 lg:grid-cols-[minmax(0,440px)_minmax(0,1fr)]">
      <div>
        {ready && (
          <video
            ref={video}
            src={api.previewUrl(job.id, "source")}
            data-testid="video"
            controls
            playsInline
            className="max-h-[52vh] w-full rounded-3xl bg-black ring-1 ring-white/20"
          />
        )}
        {!list && (
          <p className="mt-4 text-[18px] text-white/80">
            Finding every cut. This takes about a minute.
          </p>
        )}
      </div>
      {list && (
        <div className="space-y-8">
          <section>
            <h2 className="title">{list.shots.length} shots</h2>
            <ul className="mt-3 grid grid-cols-[repeat(auto-fill,minmax(96px,1fr))] gap-2">
              {list.shots.map((s, i) => (
                <li key={i}>
                  <button
                    type="button"
                    data-testid="piece"
                    aria-label={`Play shot ${i + 1}, ${(s.end - s.start).toFixed(1)} s`}
                    onClick={() => jump(s.start)}
                    className="group relative block w-full overflow-hidden rounded-xl bg-white/15 hover:ring-[3px] hover:ring-sun"
                  >
                    <img
                      src={api.refUrl(
                        job.id,
                        Math.round(((s.start + s.end) / 2) * 1000),
                      )}
                      alt=""
                      width={120}
                      height={68}
                      loading="lazy"
                      onError={hide}
                      className="aspect-video w-full object-cover"
                    />
                    <span className="absolute bottom-1 left-1 rounded-md bg-black/75 px-1.5 text-[13px] tabular-nums">
                      {(s.end - s.start).toFixed(1)} s
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
          {sounds.length > 0 && (
            <section>
              <h2 className="title">Sound</h2>
              <ul className="mt-3 grid gap-3 sm:grid-cols-2">
                {sounds.map((k) => (
                  <li key={k}>
                    <div className="flex justify-between">
                      {SOUND[k]}
                      <a
                        className="link text-[15px]"
                        href={api.fileUrl(job.id, k, true)}
                      >
                        Save
                      </a>
                    </div>
                    <audio
                      controls
                      preload="none"
                      src={api.fileUrl(job.id, k)}
                      aria-label={SOUND[k]}
                      className="mt-1.5 h-10 w-full"
                    />
                  </li>
                ))}
              </ul>
            </section>
          )}
          <section>
            <h2 className="title">Captions</h2>
            <p className="mt-2 text-[18px] leading-relaxed text-white/80">
              {!parts?.words
                ? "Reading them now. You can go on without waiting."
                : parts.words.length
                  ? parts.words.map((w) => w.t).join(" ")
                  : "This reel has none."}
            </p>
          </section>
          <Layers job={job} onError={onError} onChange={onChange} />
        </div>
      )}
    </div>
  );
}

/** The original as a project that can be edited: made by a job of its own. */
function Layers({
  job,
  onError,
  onChange,
}: {
  job: Job;
  onError: Fail;
  onChange: () => void;
}) {
  const [made, setMade] = useState<Job | null>(null);
  const [clean, setClean] = useState(false);
  const [note, setNote] = useState("");
  const lid = job.layers_job;
  useEffect(() => {
    if (!lid) return;
    let alive = true;
    let t = 0;
    const look = () =>
      api
        .job(lid)
        .then((j) => {
          if (!alive) return;
          setMade(j);
          if (j.status === "queued" || j.status === "running")
            t = window.setTimeout(look, 2000);
        })
        .catch(() => alive && (t = window.setTimeout(look, 4000)));
    look();
    return () => {
      alive = false;
      clearTimeout(t);
    };
  }, [lid]);
  const all = Object.values(made?.stages ?? {});
  const pct = Math.round(
    (100 *
      all.filter((s) => s.status === "done" || s.status === "skipped").length) /
      Math.max(1, all.length),
  );
  const stopped = made?.status === "failed" || made?.status === "cancelled";

  return (
    <details className="rounded-2xl bg-white/10 p-5">
      <summary className="font-semibold">
        Get the original as an editable project
      </summary>
      <p className="mt-2 text-white/80">
        Every shot, caption and sound on its own layer, for CapCut or Premiere
        Pro.
      </p>
      {!lid || stopped ? (
        <>
          <div className="mt-2 max-w-sm">
            <Toggle
              label="Also remove its text (slower)"
              on={clean}
              onChange={setClean}
            />
          </div>
          <button
            type="button"
            data-testid="start-layers"
            className="btn mt-2 hover:bg-white/15"
            onClick={() =>
              (stopped && lid ? api.retry(lid) : api.startLayers(job.id, clean))
                .then(() => (setMade(null), onChange()))
                .catch((e) => onError(netError(e)))
            }
          >
            {stopped ? "Try again" : "Make it"}
          </button>
        </>
      ) : made?.status === "done" ? (
        <div className="mt-3 flex flex-wrap gap-2" data-testid="layers">
          <button
            type="button"
            className="btn hover:bg-white/15"
            onClick={() =>
              api
                .openCapcut(lid)
                .then(() => setNote("Opening CapCut…"))
                .catch((e) => onError(netError(e)))
            }
          >
            Open in CapCut
          </button>
          <a
            className="btn hover:bg-white/15"
            href={api.fileUrl(lid, "premiere_xml", true)}
          >
            Save for Premiere Pro
          </a>
          <span role="status">{note}</span>
        </div>
      ) : (
        <p className="mt-3" data-testid="layers-status">
          {made?.status === "running"
            ? `Making it: ${pct}%`
            : "Waiting to start…"}
        </p>
      )}
    </details>
  );
}

// ------------------------------------------------------------------ the clips to film

interface CardsProps {
  job: Job;
  rows: ShotRow[];
  clips: Clip[];
  clipOf: (r: ShotRow) => string | null;
  onPick: (row: number, clip: string) => void;
  onAdded: () => Promise<unknown>;
  onError: Fail;
}

export function ClipCards(p: CardsProps) {
  const rank = (r: ShotRow) => (p.clipOf(r) ? 2 : r.quick ? 1 : 0);
  return (
    <ul className="mt-8 grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-3">
      {[...p.rows]
        .sort((a, b) => rank(a) - rank(b) || a.id - b.id)
        .map((r) => (
          <Card key={r.id} {...p} row={r} clip={p.clipOf(r)} />
        ))}
    </ul>
  );
}

function Card({
  job,
  row,
  clip,
  clips,
  onPick,
  onAdded,
  onError,
}: CardsProps & { row: ShotRow; clip: string | null }) {
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const theirs = clip === "reel";

  async function add(f: File | undefined) {
    if (!f) return;
    setBusy(true);
    const fd = new FormData();
    fd.append("files", f);
    try {
      onPick(row.id, (await api.addClips(fd)).ids[0]);
      await onAdded();
    } catch (e) {
      onError(netError(e));
    }
    setBusy(false);
    setOpen(false);
  }

  return (
    <li
      data-testid="need-row"
      className="rounded-3xl bg-white p-4"
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        e.stopPropagation();
        add(e.dataTransfer.files?.[0]);
      }}
    >
      <div className="flex gap-3">
        <figure className="min-w-0 flex-1">
          <img
            src={api.refUrl(job.id, Math.round(row.at * 1000))}
            alt=""
            width={200}
            height={112}
            onError={hide}
            className="aspect-video w-full rounded-xl bg-line object-cover"
          />
          <figcaption className="mt-1 text-[14px] text-soft">
            In the reel
          </figcaption>
        </figure>
        <figure className="min-w-0 flex-1">
          {theirs ? (
            <img
              src={api.refUrl(job.id, Math.round(row.at * 1000))}
              alt=""
              width={200}
              height={112}
              onError={hide}
              className="aspect-video w-full rounded-xl bg-line object-cover ring-[3px] ring-[#12805a]"
            />
          ) : clip ? (
            <img
              src={api.clipThumb(clip)}
              alt=""
              width={200}
              height={112}
              className="aspect-video w-full rounded-xl object-cover ring-[3px] ring-blue"
            />
          ) : (
            <button
              type="button"
              disabled={busy}
              onClick={() => input.current?.click()}
              className="grid aspect-video w-full place-items-center rounded-xl border-2 border-dashed border-ink/40 text-[15px] font-semibold hover:border-ink hover:bg-sun"
            >
              {busy ? "Adding…" : "Add clip"}
            </button>
          )}
          <figcaption
            className={`mt-1 text-[14px] ${theirs ? "font-semibold text-[#0d6647]" : clip ? "font-semibold text-blue" : "text-soft"}`}
          >
            {theirs
              ? row.own ? "The reel’s clip, with its sound" : "The reel’s clip"
              : clip
              ? "Your clip"
              : row.move
                ? "Optional transition"
                : row.quick
                  ? "Optional, on screen for a blink"
                  : `Film ${row.seconds} seconds`}
          </figcaption>
        </figure>
      </div>
      <h2 className="title mt-2">{theirs ? "Side clip" : row.title}</h2>
      {!clip && (
        <p className="mt-1 text-[15px] leading-snug text-soft">{row.tip}</p>
      )}
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[15px]">
        {theirs && (
          <button type="button" className="link" data-testid="use-mine" onClick={() => onPick(row.id, "mine")}>
            Use my clip
          </button>
        )}
        {!theirs && row.whose && row.whose !== "me" && (
          <button type="button" className="link" data-testid="use-reel" onClick={() => onPick(row.id, "reel")}>
            Use the reel’s clip
          </button>
        )}
        {clip && !theirs && (
          <button
            type="button"
            className="link"
            disabled={busy}
            onClick={() => input.current?.click()}
          >
            {busy ? "Adding…" : "Replace"}
          </button>
        )}
        {clips.length > 0 && !theirs && (
          <button
            type="button"
            className="link"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            Use one I have
          </button>
        )}
      </div>
      {open && (
        <div className="mt-3 grid grid-cols-4 gap-1.5">
          {clips.map((c) => (
            <button
              key={c.id}
              type="button"
              aria-label={c.name}
              title={c.name}
              className={`overflow-hidden rounded-lg ${c.id === clip ? "ring-[3px] ring-blue" : "hover:opacity-80"}`}
              onClick={() => (onPick(row.id, c.id), setOpen(false))}
            >
              <img
                src={api.clipThumb(c.id)}
                alt=""
                width={80}
                height={56}
                loading="lazy"
                className="h-14 w-full object-cover"
              />
            </button>
          ))}
        </div>
      )}
      <input
        ref={input}
        type="file"
        accept="video/*"
        className="hidden"
        aria-label={`Add a clip: ${row.title}`}
        onChange={(e) => add(e.target.files?.[0])}
      />
    </li>
  );
}

// ------------------------------------------------------------------ the text on the screen, and how it is made

/** Every text in a box of its own. What is emptied or removed is not written. */
export function Texts({
  of,
  texts,
  empty,
  onChange,
}: {
  of: string;
  texts: ReelText[];
  empty: string;
  onChange: (t: ReelText[]) => void;
}) {
  return (
    <div className="mt-3 space-y-3">
      {!texts.length && <p className="text-soft">{empty}</p>}
      {texts.map((x, i) => (
        <div key={x.id ?? `new${i}`} className="flex items-start gap-3">
          {x.img && x.id ? (
            <span className="flex min-w-0 flex-1 items-center gap-3">
              <img src={api.pictureUrl(of, x.id)} alt="" className="h-14 w-20 shrink-0 rounded-xl bg-wash object-contain p-1.5" />
              <span className="min-w-0 [overflow-wrap:anywhere]">{x.t.charAt(0).toUpperCase() + x.t.slice(1)}</span>
            </span>
          ) : (
          <textarea
            aria-label={`Text ${i + 1}`}
            data-testid="reel-text"
            rows={Math.min(8, Math.max(1, x.t.split("\n").length))}
            className="field resize-y"
            value={x.t}
            onChange={(e) =>
              onChange(texts.map((q, k) => (k === i ? { ...q, t: e.target.value } : q)))
            }
          />
          )}
          <button
            type="button"
            className="link mt-2 shrink-0 text-[15px]"
            aria-label={x.img ? `Remove picture: ${x.t}` : `Remove text ${i + 1}`}
            onClick={() => onChange(texts.filter((_, k) => k !== i))}
          >
            Remove
          </button>
        </div>
      ))}
      <button
        type="button"
        data-testid="add-text"
        className="btn"
        onClick={() => onChange([...texts, { t: "" }])}
      >
        Add text
      </button>
    </div>
  );
}

export function WaysPanel({
  kind,
  ways,
  onChange,
}: {
  kind: ShotListData["kind"];
  ways: Ways;
  onChange: (w: Partial<Ways>) => void;
}) {
  const sound = ways.sound || (kind.talked ? "mine" : "reel");
  return (
    <section className="rounded-3xl bg-white p-6" data-testid="ways">
      <h2 className="title">How it is made</h2>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-1">
        <span id="sound-of">Sound</span>
        <span role="group" aria-labelledby="sound-of" className="flex rounded-full bg-wash p-1">
          {([["mine", "My voice"], ["reel", "The reel’s sound"]] as const).map(([k, name]) => (
            <button
              key={k}
              type="button"
              aria-pressed={sound === k}
              className={`h-9 rounded-full px-3.5 text-[15px] font-semibold ${sound === k ? "bg-ink text-white" : "hover:bg-line"}`}
              onClick={() => onChange({ sound: k })}
            >
              {name}
            </button>
          ))}
        </span>
      </div>
      <Toggle label="Captions that follow the voice" on={ways.captions ?? !!kind.captions} onChange={(captions) => onChange({ captions })} />
      <Toggle label="Extra zooms, flashes and transitions" on={ways.effects ?? kind.style === "song"} onChange={(effects) => onChange({ effects })} />
      <p className="mt-2 text-[15px] text-soft">It starts out like the reel. Text on the screen stays, with or without captions.</p>
    </section>
  );
}

// ------------------------------------------------------------------ changes, in words

// one tap: sent as they are
const IDEAS = [
  "Bigger text",
  "Text further down",
  "No captions",
  "Captions as I speak",
  "Brighter",
  "Less zoom",
  "No transitions",
  "Less colour",
  "My voice louder",
  "No music",
];

export function Ask({
  job,
  active,
  disabled,
  onAgain,
  onUndo,
  onError,
}: {
  job: Job;
  active: boolean;
  disabled: boolean;
  onAgain: () => void;
  onUndo?: () => void;
  onError: Fail;
}) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<Wish[]>([]);
  const waits = said.some((s) => s.state === "waiting");
  useEffect(() => {
    let alive = true;
    const look = () =>
      api
        .asks(job.id)
        .then((L) => alive && setSaid(L))
        .catch(() => undefined);
    look();
    const t = waits || active ? window.setInterval(look, 2000) : 0;
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [job.id, job.finished, waits, active]);

  async function send(phrase?: string) {
    const t = (phrase ?? text).trim();
    if (!t) return;
    setBusy(true);
    onError(null);
    try {
      const got = await api.ask(job.id, t);
      if (phrase === undefined) setText("");
      setSaid(await api.asks(job.id));
      if (!got.waiting) onAgain();
    } catch (e) {
      onError(netError(e));
    }
    setBusy(false);
  }

  return (
    <section data-testid="ask">
      <div className="flex items-baseline justify-between gap-4">
        <h2 className="title" id="ask-title">
          What should change?
        </h2>
        {onUndo && (
          <button type="button" data-testid="undo" className="link text-[15px] disabled:opacity-45" disabled={active || disabled} onClick={onUndo}>
            Undo the last change
          </button>
        )}
      </div>
      <form
        className="mt-3"
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
      >
        <textarea
          aria-labelledby="ask-title"
          data-testid="ask-text"
          rows={3}
          maxLength={600}
          className="field resize-none"
          placeholder="Say it your way, in English or Hindi. For example: no captions, only the text, and make it bigger"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              if (!disabled && !busy) send();
            }
          }}
        />
        <div className="mt-2 flex flex-wrap gap-1.5">
          {IDEAS.map((i) => (
            <button
              key={i}
              type="button"
              data-testid="one-tap"
              disabled={disabled || busy}
              className="rounded-full bg-wash px-3 py-1 text-[14px] hover:bg-sun disabled:opacity-50"
              onClick={() => send(i)}
            >
              {i}
            </button>
          ))}
        </div>
        <button
          type="submit"
          data-testid="ask-send"
          className="btn-main mt-3 h-11 w-full text-[16px]"
          disabled={disabled || busy || !text.trim()}
        >
          {busy ? "Sending…" : "Change it"}
        </button>
      </form>
      <ul aria-live="polite" className="mt-4 space-y-3 empty:hidden">
        {said
          .slice(-6)
          .reverse()
          .map((s) => (
            <li key={s.id} data-testid="answer" className="[overflow-wrap:anywhere]">
              <p className="text-soft">“{s.text}”</p>
              <p className={s.state === "done" ? "font-semibold" : ""}>
                {s.state === "waiting"
                  ? active
                    ? "In line. It is read as soon as this step is done."
                    : "Waiting to be read"
                  : s.answer}
              </p>
            </li>
          ))}
      </ul>
      <p className="mt-4 text-soft">
        You can also click any shot or word on the timeline.
      </p>
    </section>
  );
}

// ------------------------------------------------------------------ one shot, one word

const TR: Record<string, string> = {
  flash: "Flash",
  whipl: "Whip left",
  whipr: "Whip right",
  whipu: "Whip up",
  whipd: "Whip down",
  zoomin: "Zoom through",
  zoomout: "Zoom back",
  spin: "Spin",
  burn: "Light burn",
  blink: "Blink",
  mask: "Reveal behind you",
  hand: "Hand swipe",
};
const FX: Record<string, string> = {
  pflash: "White flash on me",
  light: "Soft light on me",
  spot: "Spotlight on me",
  depth: "3D push",
};
const ZOOM: [string, string][] = [
  ["reference", "Same as the reel"],
  ["none", "None"],
  ["in", "Slowly in"],
  ["out", "Slowly out"],
];
const SPOT = [
  "Centre",
  "Bottom",
  "Top",
  "Left",
  "Right",
  "Bottom left",
  "Bottom right",
];

function Head({ title, onDone }: { title: string; onDone: () => void }) {
  return (
    <div className="flex items-baseline justify-between">
      <h2 className="title">{title}</h2>
      <button type="button" className="link" onClick={onDone}>
        Done
      </button>
    </div>
  );
}

function Choice({
  label,
  value,
  onChange,
  options,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: [string, string][];
}) {
  return (
    <label className="mt-4 block">
      <span className="mb-1 block font-semibold">{label}</span>
      <select
        className="field"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        {options.map(([v, t]) => (
          <option key={v} value={v}>
            {t}
          </option>
        ))}
      </select>
    </label>
  );
}

export function ShotPanel({
  job,
  plan,
  shot,
  change: c,
  onChange,
  onDone,
}: {
  job: Job;
  plan: Plan;
  shot: Plan["shots"][number];
  change: ShotChange;
  onChange: (c: ShotChange) => void;
  onDone: () => void;
}) {
  const now = c.option ?? shot.option;
  return (
    <div data-testid="shot-panel">
      <Head title={`Shot ${shot.i + 1}`} onDone={onDone} />
      <h3 className="mb-2 mt-4 font-semibold">Clip</h3>
      {shot.reel && (
        <p>
          This one comes from the reel.{" "}
          <a className="link" href={`#/project/${job.id}/clips`}>
            Take one of mine
          </a>
        </p>
      )}
      <div className="grid grid-cols-3 gap-2">
        {shot.options.map((name, k) => (
          <button
            key={k}
            type="button"
            data-testid="option"
            aria-pressed={k === now}
            aria-label={`Use ${name}`}
            className={`overflow-hidden rounded-lg bg-line ${k === now ? "ring-[3px] ring-blue" : "hover:opacity-80"}`}
            onClick={() => onChange({ option: k })}
          >
            <img
              src={api.shotUrl(job.id, shot.i, k)}
              alt=""
              width={120}
              height={68}
              loading="lazy"
              onError={hide}
              className="aspect-video w-full object-cover"
            />
          </button>
        ))}
      </div>
      {shot.i > 0 && (
        <Choice
          label="Transition"
          value={(c.tr !== undefined ? c.tr : shot.tr) ?? ""}
          onChange={(v) => onChange({ tr: v || null })}
          options={[
            ["", "None"],
            ...(shot.tr === "hand"
              ? [["hand", "Hand swipe"] as [string, string]]
              : []),
            ...plan.transitions.map((t): [string, string] => [t, TR[t] ?? t]),
          ]}
        />
      )}
      <Choice
        label="Zoom"
        value={c.zoom ?? shot.zoom}
        onChange={(v) => onChange({ zoom: v })}
        options={ZOOM}
      />
      {shot.end - shot.start >= 0.7 && shot.speed !== "fixed" && (
        <Choice
          label="Speed"
          value={c.speed ?? shot.speed ?? "normal"}
          onChange={(v) => onChange({ speed: v })}
          options={[
            ["normal", "Normal"],
            ["ramp", "Speed ramp: fast, then slow motion"],
          ]}
        />
      )}
      <Choice
        label="Effect"
        value={(c.fx !== undefined ? c.fx : shot.fx) ?? ""}
        onChange={(v) => onChange({ fx: v || null })}
        options={[
          ["", "None"],
          ...plan.effects.map((f): [string, string] => [f, FX[f] ?? f]),
        ]}
      />
    </div>
  );
}

export function WordPanel({
  word,
  change: c,
  onChange,
  onDone,
}: {
  word: Plan["words"][number];
  change: WordChange;
  onChange: (c: WordChange) => void;
  onDone: () => void;
}) {
  return (
    <div data-testid="word-panel">
      <Head title="Caption" onDone={onDone} />
      <label className="mt-4 block">
        <span className="mb-1 block font-semibold">Text</span>
        <input
          data-testid="word-text"
          className="field"
          autoComplete="off"
          disabled={c.deleted}
          value={c.t ?? word.t}
          onChange={(e) => onChange({ t: e.target.value })}
        />
      </label>
      {!word.behind && (
        <Choice
          label="Position"
          value={c.spot == null ? "" : String(c.spot)}
          onChange={(v) => onChange({ spot: v === "" ? null : Number(v) })}
          options={[
            ["", "Leave it"],
            ...SPOT.map((s, k): [string, string] => [String(k), s]),
          ]}
        />
      )}
      <button
        type="button"
        className="btn mt-5"
        onClick={() => onChange({ deleted: !c.deleted })}
      >
        {c.deleted ? "Keep this caption" : "Delete this caption"}
      </button>
    </div>
  );
}

// ------------------------------------------------------------------ all clips

function TagBox({
  tags,
  onChange,
}: {
  tags: string[];
  onChange: (t: string[]) => void;
}) {
  const [text, setText] = useState(tags.join(", "));
  useEffect(() => setText(tags.join(", ")), [tags]);
  const save = () => {
    const t = text
      .split(",")
      .map((x) => x.trim().toLowerCase())
      .filter(Boolean);
    if (t.join() !== tags.join()) onChange(t);
  };
  return (
    <input
      aria-label="Tags"
      placeholder="tags"
      spellCheck={false}
      className="w-24 min-w-0 rounded-md bg-wash px-2 py-0.5 text-[13px]"
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={save}
      onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
    />
  );
}

export function Library({
  clips,
  onClose,
  onChanged,
  onError,
}: {
  clips: Clip[];
  onClose: () => void;
  onChanged: () => Promise<unknown>;
  onError: Fail;
}) {
  const box = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(0);
  const [tag, setTag] = useState<string | null>(null);
  const tags = [...new Set(clips.flatMap((c) => c.tags))].sort();
  const shown = clips.filter((c) => !tag || c.tags.includes(tag));
  const prefs = (c: Clip, p: ClipPrefs) =>
    api
      .clipPrefs(c.id, p)
      .then(onChanged)
      .catch((e) => (onError(netError(e)), box.current?.close()));
  useEffect(() => box.current?.showModal(), []);

  async function add(files: FileList | null) {
    for (const f of Array.from(files ?? [])) {
      setBusy((n) => n + 1);
      const fd = new FormData();
      fd.append("files", f);
      await api
        .addClips(fd)
        .catch((e) => (onError(netError(e)), box.current?.close()));
      setBusy((n) => n - 1);
      await onChanged();
    }
  }
  async function remove(c: Clip) {
    if (
      !confirm(
        `Delete ${c.name}? An edit that uses it can’t be changed any more.`,
      )
    )
      return;
    await api
      .removeClip(c.id)
      .catch((e) => (onError(netError(e)), box.current?.close()));
    await onChanged();
  }

  return (
    <dialog
      ref={box}
      onClose={onClose}
      aria-label="My clips"
      className="m-auto max-h-[84vh] w-[min(820px,calc(100vw-32px))] overscroll-contain rounded-3xl p-6 backdrop:bg-black/60"
    >
      <div className="flex items-center justify-between gap-3">
        <h2 className="display text-[28px]">My clips</h2>
        <span className="flex gap-2">
          <button
            type="button"
            className="btn"
            disabled={busy > 0}
            onClick={() => input.current?.click()}
          >
            {busy ? `Adding ${busy}…` : "Add clips"}
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => box.current?.close()}
          >
            Done
          </button>
        </span>
      </div>
      {!clips.length && (
        <p className="mt-4 text-soft">
          No clips yet. Add the videos you film here.
        </p>
      )}
      {clips.length > 0 && (
        <p className="mt-2 text-[15px] text-soft">
          Star the clips you love: it picks them more. “Never” keeps a clip out
          of every edit. Tags like gym or night help you find them.
        </p>
      )}
      {tags.length > 0 && (
        <div
          className="mt-3 flex flex-wrap gap-1.5"
          role="group"
          aria-label="Show clips with a tag"
        >
          {[null, ...tags].map((t) => (
            <button
              key={t ?? "all"}
              type="button"
              aria-pressed={tag === t}
              className={`rounded-full px-3 py-1 text-[14px] ${tag === t ? "bg-ink text-white" : "bg-wash hover:bg-sun"}`}
              onClick={() => setTag(t)}
            >
              {t ?? "All"}
            </button>
          ))}
        </div>
      )}
      <ul className="mt-5 grid grid-cols-2 gap-4 sm:grid-cols-4">
        {shown.map((c) => (
          <li key={c.id} data-testid="library-clip" className="min-w-0">
            <div className="relative">
              <img
                src={api.clipThumb(c.id)}
                alt=""
                width={170}
                height={120}
                loading="lazy"
                className={`aspect-[4/3] w-full rounded-xl bg-line object-cover ${c.never ? "opacity-35 grayscale" : ""}`}
              />
              <button
                type="button"
                aria-pressed={c.fav}
                aria-label={`${c.fav ? "Unstar" : "Star"} ${c.name}`}
                title="Favourite"
                className={`absolute right-1.5 top-1.5 grid h-8 w-8 place-items-center rounded-full text-[18px] ${c.fav ? "bg-sun" : "bg-black/45 text-white hover:bg-sun hover:text-ink"}`}
                onClick={() => prefs(c, { fav: !c.fav })}
              >
                ★
              </button>
            </div>
            <div className="mt-1 flex items-center justify-between gap-2 text-[14px]">
              <button
                type="button"
                aria-pressed={c.never}
                className={
                  c.never
                    ? "font-semibold text-now"
                    : "text-soft hover:text-now"
                }
                onClick={() => prefs(c, { never: !c.never })}
              >
                {c.never ? "Never used" : "Never use"}
              </button>
              <TagBox tags={c.tags} onChange={(tags) => prefs(c, { tags })} />
            </div>
            <div className="mt-1 flex justify-between gap-2 text-[14px] text-soft">
              <span className="truncate">{c.name}</span>
              {c.removable && (
                <button
                  type="button"
                  className="hover:text-now"
                  aria-label={`Delete ${c.name}`}
                  onClick={() => remove(c)}
                >
                  Delete
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
      <input
        ref={input}
        type="file"
        multiple
        accept="video/*"
        className="hidden"
        aria-label="Add clips"
        onChange={(e) => add(e.target.files)}
      />
    </dialog>
  );
}
