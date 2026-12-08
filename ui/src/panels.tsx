import { useEffect, useRef, useState } from "react";
import { api, netError, type ApiErrorBody, type Clip, type Job, type Plan, type ShotChange, type ShotListData, type ShotRow, type WordChange } from "./api";
import Problem from "./components/Problem";
import { Toggle } from "./components/Toggle";
import type { Picked } from "./Timeline";

type Fail = (e: ApiErrorBody | null) => void;

// ------------------------------------------------------------------ Clips: what to film

interface ClipsProps {
  job: Job;
  list: ShotListData | null;
  clips: Clip[];
  clipOf: (r: ShotRow) => string | null;
  onPick: (row: number, clip: string) => void;
  onAdded: () => Promise<unknown>;
  onLibrary: () => void;
  captions: boolean;
  effects: boolean;
  onCaptions: (v: boolean) => void;
  onEffects: (v: boolean) => void;
  onError: Fail;
}

export function ClipsPanel(p: ClipsProps) {
  const [copied, setCopied] = useState(false);
  if (!p.list) return <p className="text-soft">Your list of clips to film appears here once the cuts are found.</p>;
  const todo = p.list.rows.filter((r) => !p.clipOf(r) && !r.quick);
  const rest = p.list.rows.filter((r) => p.clipOf(r) || r.quick);

  async function copy() {
    try {
      await navigator.clipboard.writeText([`Film for “${p.job.title}”:`, ...todo.map((r, i) => `${i + 1}. ${r.title}, ${r.seconds} seconds. ${r.tip}`)].join("\n"));
      setCopied(true);
      setTimeout(() => setCopied(false), 2500);
    } catch {
      p.onError({ code: "", message: "The list could not be copied.", fix: "Your browser blocked it." });
    }
  }

  return (
    <div data-testid="shot-list">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="title" data-testid="need">
          {todo.length ? `Film ${todo.length} ${todo.length === 1 ? "clip" : "clips"}` : "You have every clip"}
        </h2>
        {todo.length > 0 && (
          <button type="button" className="link text-[14px]" onClick={copy}>
            {copied ? "Copied" : "Copy list"}
          </button>
        )}
      </div>
      <p className="mt-1 text-soft">{todo.length ? "Skip any you like. Other clips fill the gaps." : "Ready when you are."}</p>
      <ul className="mt-3 divide-y divide-line">
        {[...todo, ...rest].map((r) => (
          <Row key={r.id} {...p} row={r} clip={p.clipOf(r)} />
        ))}
      </ul>
      <div className="mt-4 border-t border-line pt-2">
        <Toggle label="Add captions" on={p.captions} onChange={p.onCaptions} />
        <Toggle label="Add flashes on me" on={p.effects} onChange={p.onEffects} />
        <button type="button" className="link mt-2" onClick={p.onLibrary}>
          See all my clips ({p.clips.length})
        </button>
      </div>
    </div>
  );
}

function Row({ job, row, clip, clips, onPick, onAdded, onError }: ClipsProps & { row: ShotRow; clip: string | null }) {
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const input = useRef<HTMLInputElement>(null);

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
      className="py-3"
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        e.stopPropagation();
        add(e.dataTransfer.files?.[0]);
      }}
    >
      <div className="flex gap-3">
        <img src={clip ? api.clipThumb(clip) : api.refUrl(job.id, Math.round(row.at * 1000))} alt="" width={96} height={60} className="h-[60px] w-24 shrink-0 rounded-md bg-black object-cover" />
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline justify-between gap-2">
            <h3 className="truncate font-semibold">{row.title}</h3>
            <span className={`shrink-0 text-[14px] ${clip ? "font-medium text-blue" : "text-soft"}`}>{clip ? "Added" : row.quick ? "Optional" : `${row.seconds} s`}</span>
          </div>
          {!clip && <p className="text-[14px] leading-snug text-soft">{row.tip}</p>}
          <div className="mt-1 flex flex-wrap gap-x-4 text-[14px]">
            <button type="button" className="link" disabled={busy} onClick={() => input.current?.click()}>
              {busy ? "Adding…" : clip ? "Replace" : "Add clip"}
            </button>
            {clips.length > 0 && (
              <button type="button" className="link" aria-expanded={open} onClick={() => setOpen(!open)}>
                Use one I have
              </button>
            )}
          </div>
        </div>
      </div>
      {open && (
        <div className="mt-2 grid grid-cols-4 gap-1.5">
          {clips.map((c) => (
            <button key={c.id} type="button" aria-label={c.name} title={c.name} className={`overflow-hidden rounded-md ${c.id === clip ? "ring-2 ring-blue" : "hover:opacity-80"}`} onClick={() => (onPick(row.id, c.id), setOpen(false))}>
              <img src={api.clipThumb(c.id)} alt="" width={80} height={56} loading="lazy" className="h-14 w-full object-cover" />
            </button>
          ))}
        </div>
      )}
      <input ref={input} type="file" accept="video/*" className="hidden" aria-label={`Add a clip: ${row.title}`} onChange={(e) => add(e.target.files?.[0])} />
    </li>
  );
}

// ------------------------------------------------------------------ Change: the chosen shot or word

const TR: Record<string, string> = {
  flash: "Flash", whipl: "Whip left", whipr: "Whip right", whipu: "Whip up", whipd: "Whip down", zoomin: "Zoom through", zoomout: "Zoom back",
  spin: "Spin", burn: "Light burn", blink: "Blink", mask: "Reveal behind you",
};
const FX: Record<string, string> = { pflash: "White flash on me", light: "Soft light on me" };
const ZOOM: [string, string][] = [["reference", "Same as the reel"], ["none", "None"], ["in", "Slowly in"], ["out", "Slowly out"]];
const SPOT = ["Centre", "Bottom", "Top", "Left", "Right", "Bottom left", "Bottom right"];

interface ChangeProps {
  job: Job;
  plan: Plan | null;
  picked: Picked;
  shots: Record<number, ShotChange>;
  words: Record<number, WordChange>;
  onShot: (i: number, c: ShotChange) => void;
  onWord: (i: number, c: WordChange) => void;
  onDone: () => void;
  onError: Fail;
}

export function ChangePanel({ job, plan, picked, shots, words, onShot, onWord, onDone, onError }: ChangeProps) {
  if (!plan)
    return (
      <>
        <h2 className="title">Nothing to change yet</h2>
        <p className="mt-1 text-soft">Make your edit first. Then click any shot or word on the timeline to change it.</p>
      </>
    );
  const shot = picked?.kind === "shot" ? plan.shots.find((s) => s.i === picked.i) : undefined;
  const word = picked?.kind === "word" ? plan.words.find((w) => w.i === picked.i) : undefined;

  if (shot) {
    const c = shots[shot.i] ?? {};
    const now = c.option ?? shot.option;
    return (
      <div data-testid="shot-panel">
        <div className="flex items-baseline justify-between">
          <h2 className="title">Shot {shot.i + 1}</h2>
          <button type="button" className="link text-[14px]" onClick={onDone}>
            Done
          </button>
        </div>
        <h3 className="mb-2 mt-4 font-medium">Clip</h3>
        <div className="grid grid-cols-3 gap-2">
          {shot.options.map((name, k) => (
            <button key={k} type="button" data-testid="option" aria-pressed={k === now} aria-label={`Use ${name}`} className={`overflow-hidden rounded-md bg-line ${k === now ? "ring-[3px] ring-blue" : "hover:opacity-80"}`} onClick={() => onShot(shot.i, { option: k })}>
              <img src={api.shotUrl(job.id, shot.i, k)} alt="" onError={(e) => (e.currentTarget.style.visibility = "hidden")} width={120} height={68} loading="lazy" className="aspect-video w-full object-cover" />
            </button>
          ))}
        </div>
        {shot.i > 0 && (
          <Choice label="Transition" value={(c.tr !== undefined ? c.tr : shot.tr) ?? ""} onChange={(v) => onShot(shot.i, { tr: v || null })} options={[["", "None"], ...plan.transitions.map((t): [string, string] => [t, TR[t] ?? t])]} />
        )}
        <Choice label="Zoom" value={c.zoom ?? shot.zoom} onChange={(v) => onShot(shot.i, { zoom: v })} options={ZOOM} />
        <Choice label="Effect" value={(c.fx !== undefined ? c.fx : shot.fx) ?? ""} onChange={(v) => onShot(shot.i, { fx: v || null })} options={[["", "None"], ...plan.effects.map((f): [string, string] => [f, FX[f] ?? f])]} />
      </div>
    );
  }

  if (word) {
    const c = words[word.i] ?? {};
    return (
      <div data-testid="word-panel">
        <div className="flex items-baseline justify-between">
          <h2 className="title">Caption</h2>
          <button type="button" className="link text-[14px]" onClick={onDone}>
            Done
          </button>
        </div>
        <label className="mt-4 block">
          <span className="mb-1 block font-medium">Text</span>
          <input data-testid="word-text" className="field" autoComplete="off" disabled={c.deleted} value={c.t ?? word.t} onChange={(e) => onWord(word.i, { t: e.target.value })} />
        </label>
        {!word.behind && (
          <Choice label="Position" value={c.spot == null ? "" : String(c.spot)} onChange={(v) => onWord(word.i, { spot: v === "" ? null : Number(v) })} options={[["", "Leave it"], ...SPOT.map((s, k): [string, string] => [String(k), s])]} />
        )}
        <button type="button" className="btn mt-5" onClick={() => onWord(word.i, { deleted: !c.deleted })}>
          {c.deleted ? "Keep this caption" : "Delete this caption"}
        </button>
      </div>
    );
  }

  return (
    <>
      <h2 className="title">Change anything</h2>
      <p className="mt-1 text-soft">Click a shot or a word on the timeline.</p>
      <Rate job={job} onError={onError} />
    </>
  );
}

function Choice({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: [string, string][] }) {
  return (
    <label className="mt-4 block">
      <span className="mb-1 block font-medium">{label}</span>
      <select className="field" value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map(([v, t]) => (
          <option key={v} value={v}>
            {t}
          </option>
        ))}
      </select>
    </label>
  );
}

const ASK: [string, string][] = [["clips", "Clips"], ["transitions", "Transitions"], ["zooms", "Zooms"], ["text", "Captions"], ["effects", "Flashes"]];

function Rate({ job, onError }: { job: Job; onError: Fail }) {
  const [v, setV] = useState<Record<string, number>>({});
  const [note, setNote] = useState("");
  const [learned, setLearned] = useState<string[] | null>(null);

  async function send() {
    try {
      setLearned((await api.verdict(job.id, { verdict: v, note })).learned);
    } catch (e) {
      onError(netError(e));
    }
  }

  return (
    <section data-testid="rate" className="mt-7 border-t border-line pt-5">
      <h3 className="font-semibold">Rate this edit</h3>
      {learned ? (
        <p role="status" className="mt-2 text-soft">
          Saved for your next edit. {learned.join(" ")}
        </p>
      ) : (
        <>
          <p className="text-soft">Your next edit will follow it.</p>
          <ul className="mt-2">
            {ASK.map(([k, label]) => (
              <li key={k} role="group" aria-label={label} className="flex items-center justify-between py-1">
                {label}
                <span className="flex gap-1">
                  {([[1, "Good"], [-1, "Bad"]] as const).map(([x, t]) => (
                    <button key={t} type="button" aria-pressed={v[k] === x} className={`h-8 rounded-lg px-3 font-medium ${v[k] === x ? "bg-ink text-white" : "text-soft hover:bg-wash hover:text-ink"}`} onClick={() => setV({ ...v, [k]: v[k] === x ? 0 : x })}>
                      {t}
                    </button>
                  ))}
                </span>
              </li>
            ))}
          </ul>
          <input aria-label="Note" className="field mt-2" autoComplete="off" placeholder="Add a note…" value={note} onChange={(e) => setNote(e.target.value)} />
          <button type="button" className="btn mt-3" disabled={!note.trim() && !Object.values(v).some(Boolean)} onClick={send}>
            Save rating
          </button>
        </>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ Export: the edit, and the original's layers

const SOUND: [string, string][] = [["vocals", "Vocals"], ["music", "Music"], ["drums", "Drums"], ["bass", "Bass"]];
const FILES: [string, string][] = [["premiere_xml", "Premiere Pro timeline"], ["captions_srt", "Captions"], ["clean", "Video without text"]];

export function ExportPanel({ job, onChange, onError }: { job: Job; onChange: () => void; onError: Fail }) {
  const [note, setNote] = useState("");
  const capcut = (id: string) => {
    onError(null);
    api.openCapcut(id).then(() => setNote("Opening CapCut…")).catch((e) => onError(netError(e)));
  };
  return (
    <>
      <h2 className="title">Your edit</h2>
      {job.edited ? (
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" className="btn" onClick={() => capcut(job.id)}>
            Open in CapCut
          </button>
          <a className="btn" href={api.fileUrl(job.id, "final", true)}>
            Save video
          </a>
        </div>
      ) : (
        <p className="mt-1 text-soft">Appears here once it’s made.</p>
      )}
      <p role="status" className="mt-2 text-soft empty:hidden">
        {note}
      </p>
      <section className="mt-7 border-t border-line pt-5">
        <h2 className="title">The original reel</h2>
        <Layers job={job} onChange={onChange} onError={onError} onCapcut={capcut} />
      </section>
    </>
  );
}

function Layers({ job, onChange, onError, onCapcut }: { job: Job; onChange: () => void; onError: Fail; onCapcut: (id: string) => void }) {
  const [made, setMade] = useState<Job | null>(null);
  const [clean, setClean] = useState(false);
  const [busy, setBusy] = useState(false);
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
          if (j.status === "queued" || j.status === "running") t = window.setTimeout(look, 2000);
        })
        .catch(() => alive && (t = window.setTimeout(look, 4000)));
    look();
    return () => {
      alive = false;
      clearTimeout(t);
    };
  }, [lid]);

  async function start() {
    setBusy(true);
    try {
      await api.startLayers(job.id, clean);
      onChange();
    } catch (e) {
      onError(netError(e));
    }
    setBusy(false);
  }

  if (!lid || made?.status === "failed" || made?.status === "cancelled")
    return (
      <>
        {lid && <Problem error={made?.error ?? { code: "", message: "This was stopped.", fix: "" }} className="mt-2 rounded-lg" />}
        <p className="mt-1 text-soft">Split it into vocals, music, captions and shots.</p>
        <div className="mt-2">
          <Toggle label="Also remove its text (slower)" on={clean} onChange={setClean} />
        </div>
        <button type="button" data-testid="start-layers" className="btn mt-2" disabled={busy} onClick={start}>
          {busy ? "Starting…" : "Separate layers"}
        </button>
      </>
    );
  if (!made) return <p className="mt-1 text-soft">Loading…</p>;
  if (made.status !== "done") {
    const all = Object.values(made.stages);
    const done = all.filter((s) => s.status === "done" || s.status === "skipped").length;
    return (
      <div className="mt-2" data-testid="layers-status">
        <Bar value={done / Math.max(1, all.length)} />
        <p className="mt-2 text-soft">{made.status === "queued" ? "Waiting to start…" : "Separating layers… You can keep working."}</p>
      </div>
    );
  }
  const files = made.files ?? {};
  return (
    <div data-testid="layers">
      <button type="button" className="btn mt-3" onClick={() => onCapcut(made.id)}>
        Open its layers in CapCut
      </button>
      <ul className="mt-4 space-y-3">
        {SOUND.filter(([k]) => files[k]).map(([k, label]) => (
          <li key={k}>
            <div className="flex justify-between">
              <span className="font-medium">{label}</span>
              <a className="link text-[14px]" href={api.fileUrl(made.id, k, true)}>
                Save
              </a>
            </div>
            <audio controls preload="none" src={api.fileUrl(made.id, k)} aria-label={label} className="mt-1 h-9 w-full" />
          </li>
        ))}
        {FILES.filter(([k]) => files[k]).map(([k, label]) => (
          <li key={k} className="flex justify-between">
            <span className="font-medium">{label}</span>
            <a className="link text-[14px]" href={api.fileUrl(made.id, k, true)}>
              Save
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function Bar({ value }: { value: number }) {
  return (
    <div role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value * 100)} className="h-1.5 overflow-hidden rounded-full bg-line">
      <div className="h-full origin-left rounded-full bg-blue transition-transform duration-500" style={{ transform: `scaleX(${Math.max(0.02, value)})` }} />
    </div>
  );
}

// ------------------------------------------------------------------ all clips

export function Library({ clips, onClose, onChanged, onError }: { clips: Clip[]; onClose: () => void; onChanged: () => Promise<unknown>; onError: Fail }) {
  const box = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(0);
  useEffect(() => box.current?.showModal(), []);

  async function add(files: FileList | null) {
    for (const f of Array.from(files ?? [])) {
      setBusy((n) => n + 1);
      const fd = new FormData();
      fd.append("files", f);
      await api.addClips(fd).catch((e) => (onError(netError(e)), box.current?.close()));
      setBusy((n) => n - 1);
      await onChanged();
    }
  }
  async function remove(c: Clip) {
    if (!confirm(`Delete ${c.name}? An edit that uses it can’t be changed any more.`)) return;
    await api.removeClip(c.id).catch((e) => (onError(netError(e)), box.current?.close()));
    await onChanged();
  }

  return (
    <dialog ref={box} onClose={onClose} aria-label="My clips" className="m-auto max-h-[84vh] w-[min(760px,calc(100vw-32px))] overscroll-contain rounded-2xl p-6 backdrop:bg-black/50">
      <div className="flex items-center justify-between gap-3">
        <h2 className="title">My clips</h2>
        <span className="flex gap-2">
          <button type="button" className="btn" disabled={busy > 0} onClick={() => input.current?.click()}>
            {busy ? `Adding ${busy}…` : "Add clips"}
          </button>
          <button type="button" className="btn" onClick={() => box.current?.close()}>
            Done
          </button>
        </span>
      </div>
      {!clips.length && <p className="mt-4 text-soft">No clips yet. Add the videos you film here.</p>}
      <ul className="mt-5 grid grid-cols-2 gap-4 sm:grid-cols-4">
        {clips.map((c) => (
          <li key={c.id} className="min-w-0">
            <img src={api.clipThumb(c.id)} alt="" width={170} height={120} loading="lazy" className="aspect-[4/3] w-full rounded-md bg-black object-cover" />
            <div className="mt-1 flex justify-between gap-2 text-[14px] text-soft">
              <span className="truncate">{c.name}</span>
              {c.removable && (
                <button type="button" className="hover:text-now" aria-label={`Delete ${c.name}`} onClick={() => remove(c)}>
                  Delete
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
      <input ref={input} type="file" multiple accept="video/*" className="hidden" aria-label="Add clips" onChange={(e) => add(e.target.files)} />
    </dialog>
  );
}
