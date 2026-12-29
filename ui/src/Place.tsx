import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, netError, type ApiErrorBody, type Clip, type Job, type ShotListData, type Slot } from "./api";
import { usePlayer } from "./player";
import Timeline, { type Bit, type Picked } from "./Timeline";

interface Props {
  job: Job;
  list: ShotListData;
  clips: Clip[];
  slots: Record<string, Slot>;
  onSlots: (change: (old: Record<string, Slot>) => Record<string, Slot>) => void;
  onAdded: () => Promise<unknown>;
  onError: (e: ApiErrorBody | null) => void;
}

/** A clip that is shorter than its shot plays slower. */
const pace = (s: Slot, need: number) => Math.min(1, (s.seconds - 0.05) / need);
/** [the moment of the clip, how fast it plays] this many seconds into the shot. */
function moment(s: Slot, into: number, need: number): [number, number] {
  const at = s.follow ? s.at : undefined;
  if (!at?.length) return [(s.start ?? 0) + into * pace(s, need), pace(s, need)];
  const x = Math.min(at.length - 1, (into / need) * at.length);
  const k = Math.min(at.length - 2, Math.floor(x));
  if (k < 0) return [at[0], 1];
  const step = at[k + 1] - at[k];
  return [at[k] + (x - k) * step, (step * at.length) / need];
}

/** The reel on a timeline. A shot shows the reel until one of your clips is put on it. */
export default function Place({ job, list, clips, slots, onSlots, onAdded, onError }: Props) {
  const total = list.shots.at(-1)?.end ?? 0;
  const player = usePlayer(total);
  const [picked, setPicked] = useState<Picked>({ kind: "shot", i: 0 });
  const [size, setSize] = useState<[number, number]>([9, 16]);
  const [busy, setBusy] = useState<number | null>(null);
  const [seeking, setSeeking] = useState<number | null>(null); // the best part of a clip is being looked for
  const [open, setOpen] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const layers = useRef(new Map<number, HTMLVideoElement>());
  const i = picked?.i ?? 0;
  const shot = list.shots[i];
  const slot = slots[i];
  const long = shot.end - shot.start;

  // the user's clips lie over the reel while the time is in one of their shots; the reel's video leads and has the sound
  const sync = useCallback(() => {
    const v = player.video.current;
    if (!v) return;
    layers.current.forEach((el, k) => {
      const s = slots[k];
      const a = list.shots[k];
      if (!s || !a) return;
      const here = v.currentTime >= a.start - 0.001 && v.currentTime < a.end - 0.001;
      const [want, sp] = moment(s, here ? v.currentTime - a.start : 0, a.end - a.start);
      el.style.visibility = here ? "visible" : "hidden";
      if (el.readyState === 0) return;
      if (here && !v.paused) {
        el.playbackRate = Math.min(4, Math.max(0.1, sp + (want - el.currentTime)));
        if (el.paused) void el.play().catch(() => undefined);
        if (Math.abs(el.currentTime - want) > 0.25 && !el.seeking) el.currentTime = want;
      } else {
        if (!el.paused) el.pause();
        if (Math.abs(el.currentTime - want) > 0.04 && !el.seeking) el.currentTime = want;
      }
    });
  }, [slots, list.shots, player.video]);
  useEffect(() => {
    const v = player.video.current;
    if (!v) return;
    let raf = 0;
    const loop = () => {
      sync();
      raf = v.paused ? 0 : requestAnimationFrame(loop);
    };
    const go = () => (cancelAnimationFrame(raf), loop());
    const on = ["play", "pause", "seeking", "seeked", "loadeddata"];
    on.forEach((k) => v.addEventListener(k, go));
    go();
    return () => {
      cancelAnimationFrame(raf);
      on.forEach((k) => v.removeEventListener(k, go));
    };
  }, [sync, player.video]);

  const pick = useCallback((p: Picked) => (setPicked(p), setOpen(false)), []);
  const go = (k: number) => {
    player.pause();
    player.seek(list.shots[k].start + 0.04);
    pick({ kind: "shot", i: k });
  };

  const find = useCallback(
    async (k: number, clip: string) => {
      setSeeking(k);
      try {
        const { start, at } = await api.place(job.id, k, clip, true);
        onSlots((o) => (o[k]?.clip === clip && o[k].follow !== false ? { ...o, [k]: { ...o[k], start, at, follow: true } } : o));
      } catch (e) {
        onError(netError(e));
      }
      setSeeking((q) => (q === k ? null : q));
    },
    [job.id, onError, onSlots],
  );
  // clips that were placed before the moves were compared
  const asked = useRef(new Set<string>());
  useEffect(() => {
    if (seeking !== null) return;
    const next = Object.entries(slots).find(([k, s]) => s.follow !== false && !s.at && !asked.current.has(`${k}-${s.clip}`));
    if (!next) return;
    asked.current.add(`${next[0]}-${next[1].clip}`);
    void find(Number(next[0]), next[1].clip);
  }, [slots, seeking, find]);

  const put = useCallback(
    async (k: number, clip: string) => {
      onError(null);
      setPicked({ kind: "shot", i: k });
      setOpen(false);
      player.pause();
      player.seek(list.shots[k].start + 0.04);
      try {
        const { seconds } = await api.place(job.id, k, clip, false);
        asked.current.delete(`${k}-${clip}`);
        onSlots((o) => ({ ...o, [k]: { clip, seconds, start: null, follow: true } }));
      } catch (e) {
        onError(netError(e));
      }
    },
    [job.id, list.shots, onError, onSlots, player],
  );
  const add = useCallback(
    async (k: number, f: File | undefined) => {
      if (!f) return;
      setPicked({ kind: "shot", i: k });
      setBusy(k);
      const fd = new FormData();
      fd.append("files", f);
      try {
        const { ids } = await api.addClips(fd);
        await onAdded();
        await put(k, ids[0]);
      } catch (e) {
        onError(netError(e));
      }
      setBusy(null);
    },
    [onAdded, onError, put],
  );
  const back = () =>
    onSlots((o) => {
      const n = { ...o };
      delete n[i];
      return n;
    });

  const bits = useMemo<Bit[]>(
    () =>
      list.shots.map((s, k) => ({
        i: k,
        ...s,
        on: true,
        changed: !!slots[k],
        label: slots[k] ? "Yours" : undefined,
        img: slots[k] ? api.clipThumb(slots[k].clip) : api.refUrl(job.id, Math.round(((s.start + s.end) / 2) * 1000)),
      })),
    [list.shots, slots, job.id],
  );
  const none = useMemo<Bit[]>(() => [], []);
  const [px, py, pw, ph] = list.pic;
  const spare = slot ? Math.max(0, slot.seconds - 0.05 - long * pace(slot, long)) : 0;

  return (
    <section className="mt-6 rounded-3xl bg-white p-4 lg:p-6" data-testid="place">
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,380px)]">
        <div className="min-w-0">
          <div className="grid place-items-center rounded-2xl bg-black">
            <div className="relative max-w-full overflow-hidden" style={{ aspectRatio: `${size[0]} / ${size[1]}`, height: `min(40vh, calc((100vw - 72px) * ${size[1] / size[0]}))` }}>
              <video
                ref={player.video}
                src={api.previewUrl(job.id, "source")}
                data-testid="video"
                playsInline
                preload="auto"
                className="h-full w-full"
                onClick={player.toggle}
                onLoadedMetadata={(e) => setSize([e.currentTarget.videoWidth, e.currentTarget.videoHeight])}
              />
              {Object.entries(slots).map(([k, s]) => (
                <video
                  key={`${k}-${s.clip}`}
                  ref={(el) => {
                    if (el) layers.current.set(Number(k), el);
                    else layers.current.delete(Number(k));
                  }}
                  src={api.clipPreview(s.clip)}
                  data-testid="own-video"
                  muted
                  playsInline
                  preload="auto"
                  onLoadedData={sync}
                  onSeeked={sync}
                  className="pointer-events-none absolute bg-black object-cover"
                  style={{ visibility: "hidden", left: `${px * 100}%`, top: `${py * 100}%`, width: `${pw * 100}%`, height: `${ph * 100}%` }}
                />
              ))}
            </div>
          </div>
          <div className="mt-3 flex items-center gap-4">
            <button ref={player.button} type="button" className="btn min-w-[84px]" onClick={player.toggle}>
              Play
            </button>
            <span ref={player.clock} className="tabular-nums text-soft" />
          </div>
        </div>

        <div data-testid="shot-panel">
          <div className="flex items-center justify-between gap-3">
            <h2 className="title">
              Shot {i + 1} of {list.shots.length}
            </h2>
            <span className="flex gap-2">
              <button type="button" className="btn" disabled={!i} onClick={() => go(i - 1)}>
                Back
              </button>
              <button type="button" className="btn" disabled={i === list.shots.length - 1} onClick={() => go(i + 1)}>
                Next
              </button>
            </span>
          </div>
          <p className="mt-1 text-soft" role="status">
            {busy === i ? "Adding your clip…" : `${long.toFixed(1)} s, ${slot ? `your clip ${clips.find((c) => c.id === slot.clip)?.name ?? ""}` : "the reel’s own clip"}`}
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            <button type="button" data-testid="add-mine" className={slot ? "btn" : "btn-main"} disabled={busy !== null} onClick={() => input.current?.click()}>
              {slot ? "Add another clip" : "Add my clip"}
            </button>
            {clips.length > 0 && (
              <button type="button" className="btn" aria-expanded={open} disabled={busy !== null} onClick={() => setOpen(!open)}>
                Use one I have
              </button>
            )}
            {slot && (
              <button type="button" data-testid="back-to-reel" className="btn" onClick={back}>
                Back to the reel’s clip
              </button>
            )}
          </div>
          {slot && spare > 0.1 && (
            <label className="mt-5 block">
              <span className="flex justify-between">
                Start of my clip
                <span className="tabular-nums text-soft">{slot.start === null || seeking === i ? "Looking for the same moves…" : `${(slot.start ?? 0).toFixed(1)} of ${slot.seconds.toFixed(1)} s`}</span>
              </span>
              <input
                type="range"
                data-testid="start"
                className="mt-2 w-full accent-blue"
                min={0}
                max={spare}
                step={0.05}
                value={slot.start ?? 0}
                onChange={(e) => {
                  const start = Number(e.target.value);
                  player.pause();
                  player.seek(shot.start + 0.001);
                  onSlots((o) => ({ ...o, [i]: { clip: slot.clip, seconds: slot.seconds, start, follow: false } }));
                }}
              />
            </label>
          )}
          {slot && slot.follow === false && spare > 0.1 && (
            <button type="button" data-testid="find" className="btn mt-3" onClick={() => put(i, slot.clip)}>
              Find the best part again
            </button>
          )}
          {slot?.follow && !!slot.at?.length && <p className="mt-3 text-soft">You move when the reel does. The waiting in between is cut out.</p>}
          {slot && !slot.at?.length && pace(slot, long) < 0.99 && <p className="mt-3 text-soft">Your clip is shorter than this shot, so it plays a little slower.</p>}
          {open && (
            <div className="mt-4 grid max-h-[300px] grid-cols-4 gap-1.5 overflow-y-auto p-1">
              {clips.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  aria-label={c.name}
                  title={c.name}
                  className={`overflow-hidden rounded-lg ${c.id === slot?.clip ? "ring-[3px] ring-blue" : "hover:opacity-80"}`}
                  onClick={() => put(i, c.id)}
                >
                  <img src={api.clipThumb(c.id)} alt="" width={80} height={72} loading="lazy" className="h-[72px] w-full object-cover" />
                </button>
              ))}
            </div>
          )}
          <input
            ref={input}
            type="file"
            accept="video/*"
            className="hidden"
            aria-label="Add my clip"
            onChange={(e) => {
              add(i, e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </div>
      </div>
      <Timeline shots={bits} words={none} duration={total} picked={picked} onPick={pick} player={player} onFile={add} />
    </section>
  );
}
