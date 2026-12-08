import { useEffect, useRef, useState } from "react";
import { api, ApiError, type ApiErrorBody, type Clip, type Job, type ShotListData, type ShotRow } from "../api";
import { Toggle } from "../components/Toggle";

const net = (e: unknown): ApiErrorBody => (e instanceof ApiError ? e.body : { code: "network", message: "ReelForge is not answering.", fix: "Start ReelForge again." });

/** The reel in pieces, and what to film for it. wait: why it cannot be edited yet. */
export default function ShotList({ job, wait, onError, onStart }: { job: Job; wait: string; onError: (e: ApiErrorBody | null) => void; onStart: () => void }) {
  const [list, setList] = useState<ShotListData | null>(null);
  const [clips, setClips] = useState<Clip[]>([]);
  const key = `reelforge.assign.${job.id}`;
  const [mine, setMine] = useState<Record<string, string>>(() => JSON.parse(localStorage.getItem(key) ?? "{}"));
  const [captions, setCaptions] = useState(true);
  const [effects, setEffects] = useState(true);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  const load = () => Promise.all([api.shotList(job.id), api.clips()]).then(([l, c]) => (setList(l), setClips(c))).catch((e) => onError(net(e)));
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.id]);

  const put = (row: number, cid: string) => {
    const n = { ...mine, [row]: cid };
    setMine(n);
    localStorage.setItem(key, JSON.stringify(n));
  };

  if (!list) return <p className="text-neutral-300">Looking at the shots and your clips…</p>;
  const alive = new Set(clips.map((c) => c.id));
  const clipOf = (r: ShotRow) => (mine[r.id] !== undefined ? (alive.has(mine[r.id]) ? mine[r.id] : null) : r.clip);
  const todo = list.rows.filter((r) => !clipOf(r) && !r.quick);
  const blink = list.rows.filter((r) => !clipOf(r) && r.quick);
  const have = list.rows.length - todo.length - blink.length;

  async function start() {
    setBusy(true);
    onError(null);
    const assign: Record<string, string[]> = {};
    for (const r of list!.rows) {
      const c = clipOf(r);
      if (c) assign[r.id] = [c];
    }
    try {
      await api.startEdit(job.id, { assign, captions, effects });
      onStart();
    } catch (e) {
      onError(net(e));
      setBusy(false);
    }
  }

  async function copy() {
    const text = [`Film for "${job.title}":`, ...todo.map((r, i) => `${i + 1}. ${r.title} (${r.seconds} s). ${r.tip}`)].join("\n");
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2500);
    } catch {
      onError({ code: "clipboard", message: "The list could not be copied.", fix: "Select the text and copy it yourself." });
    }
  }

  return (
    <div data-testid="shot-list">
      <Strip job={job} list={list} done={(i) => !!list.rows.find((r) => r.shots.includes(i) && clipOf(r))} />

      <div className="mt-8 flex flex-wrap items-end justify-between gap-x-10 gap-y-5">
        <div>
          <h2 data-testid="need" className="poster text-[clamp(36px,4.6vw,60px)]">
            {todo.length ? `Film ${todo.length} ${todo.length === 1 ? "clip" : "clips"}` : "You have it all"}
          </h2>
          <p className="mt-3 max-w-[52ch] text-[16px] text-neutral-200">
            This reel is {list.shots.length} shots from {list.rows.length} different scenes.
            {have > 0 && todo.length > 0 && ` Your clips already cover ${have}.`}
            {blink.length > 0 && ` ${blink.length} ${blink.length === 1 ? "is" : "are"} on screen for a blink, so you can skip ${blink.length === 1 ? "it" : "them"}.`}
          </p>
        </div>
        {!!todo.length && (
          <button className="btn" onClick={copy}>
            {copied ? "Copied" : "Copy the list for my phone"}
          </button>
        )}
      </div>

      <ol className="mt-8 grid gap-x-10 lg:grid-cols-2">
        {[...todo, ...blink, ...list.rows.filter((r) => clipOf(r))].map((r) => (
          <Row key={r.id} job={job} row={r} clips={clips} clip={clipOf(r)} onPick={(c) => put(r.id, c)} onAdded={load} onError={onError} />
        ))}
      </ol>

      <div className="sticky bottom-0 z-10 -mx-5 mt-8 bg-film px-5 py-4 lg:-mx-12 lg:px-12">
        <div className="flex flex-wrap items-center gap-x-7 gap-y-3">
          <label className="flex items-center gap-2.5 text-[15px]">
            <Toggle label="Captions" on={captions} onChange={setCaptions} /> Captions
          </label>
          <label className="flex items-center gap-2.5 text-[15px]">
            <Toggle label="Flashes on you" on={effects} onChange={setEffects} /> Flashes on you
          </label>
          <span className="ml-auto text-[15px] text-neutral-300">
            {wait ? wait : !clips.length ? "Add a clip first" : todo.length ? "Missing scenes use your other clips" : ""}
          </span>
          <button data-testid="start-edit" className="btn-primary px-8 text-[17px]" disabled={busy || !!wait || !clips.length} onClick={start}>
            {busy ? "Starting" : "Edit it"}
          </button>
        </div>
      </div>
    </div>
  );
}

/** Every shot of the reel, as long as it lasts. */
function Strip({ job, list, done }: { job: Job; list: ShotListData; done: (i: number) => boolean }) {
  return (
    <div className="film -mx-5 overflow-x-auto lg:-mx-12" tabIndex={0} aria-label={`${list.shots.length} shots`}>
      <div className="flex min-w-full gap-1 px-1">
        {list.shots.map((s, i) => (
          <div key={i} className="relative h-[84px] min-w-[46px] overflow-hidden rounded-[3px] bg-neutral-800 lg:h-[104px]" style={{ flexGrow: s.end - s.start, flexBasis: `${Math.round((s.end - s.start) * 46)}px` }}>
            <img src={api.refUrl(job.id, Math.round(((s.start + s.end) / 2) * 1000))} alt="" className={`h-full w-full object-cover ${done(i) ? "" : "opacity-60"}`} />
            <span className="absolute left-0 top-0 bg-film px-1 text-[12px] font-semibold tabular-nums text-go">{i + 1}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

interface RowProps {
  job: Job;
  row: ShotRow;
  clips: Clip[];
  clip: string | null;
  onPick: (cid: string) => void;
  onAdded: () => Promise<unknown>;
  onError: (e: ApiErrorBody | null) => void;
}

function Row({ job, row, clips, clip, onPick, onAdded, onError }: RowProps) {
  const [busy, setBusy] = useState(false);
  const [drag, setDrag] = useState(false);
  const [open, setOpen] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  async function add(f: File | undefined) {
    if (!f) return;
    setBusy(true);
    onError(null);
    const fd = new FormData();
    fd.append("files", f);
    try {
      const { ids } = await api.addClips(fd);
      onPick(ids[0]);
      await onAdded();
    } catch (e) {
      onError(net(e));
    }
    setBusy(false);
    setOpen(false);
  }

  return (
    <li
      data-testid="need-row"
      className={`border-t-2 border-neutral-700 py-5 ${drag ? "bg-neutral-900" : ""}`}
      onDragOver={(e) => {
        e.preventDefault();
        setDrag(true);
      }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => {
        e.preventDefault();
        e.stopPropagation();
        setDrag(false);
        add(e.dataTransfer.files?.[0]);
      }}
    >
      <div className="flex gap-4">
        <img src={api.refUrl(job.id, Math.round(row.at * 1000))} alt="" className="h-[92px] w-[150px] shrink-0 rounded-[3px] bg-film object-cover" />
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline justify-between gap-3">
            <h3 className="text-[18px] font-semibold leading-tight text-white">{row.title}</h3>
            <span className="shrink-0 text-[14px] tabular-nums text-neutral-300">{row.quick && !clip ? "Optional" : `${row.seconds} s`}</span>
          </div>
          <p className="mt-1 text-[14px] leading-snug text-neutral-300">{row.tip}</p>
          <div className="mt-2.5 flex flex-wrap items-center gap-3">
            {clip && <img src={api.clipThumb(clip)} alt="" className="h-9 w-14 rounded-[2px] object-cover ring-2 ring-go" />}
            {clip && <span className="text-[14px] font-semibold text-go">Your clip</span>}
            <button className={clip ? "text-[14px] text-neutral-200 underline underline-offset-4 hover:text-white" : "btn py-1 text-[14px]"} disabled={busy} onClick={() => input.current?.click()}>
              {busy ? "Adding" : clip ? "Film another" : "Add the clip"}
            </button>
            {!!clips.length && (
              <button className="text-[14px] text-neutral-200 underline underline-offset-4 hover:text-white" aria-expanded={open} onClick={() => setOpen(!open)}>
                Use one I have
              </button>
            )}
          </div>
        </div>
      </div>
      {open && (
        <div className="mt-3 flex gap-2 overflow-x-auto pb-1">
          {clips.map((c) => (
            <button key={c.id} title={c.name} aria-label={c.name} onClick={() => (onPick(c.id), setOpen(false))} className={`shrink-0 rounded-[3px] ${c.id === clip ? "ring-2 ring-go" : ""}`}>
              <img src={api.clipThumb(c.id)} alt="" className="h-16 w-24 rounded-[3px] object-cover" />
            </button>
          ))}
        </div>
      )}
      <input ref={input} type="file" accept="video/*" className="hidden" onChange={(e) => add(e.target.files?.[0])} />
    </li>
  );
}
