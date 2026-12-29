import type { Going, TrainingRun } from "../api";
import { useNow } from "./bits";

export const WHO = { gemma: "The Editor", copier: "The Recreator" } as const;
const SEEN = 60; // more loops than this are one plain bar

/** 95 minutes: "1 h 35 min". Rounded, because it is only an estimate. */
export function about(seconds: number): string {
  const m = Math.max(5, Math.round(seconds / 300) * 5);
  return m < 60 ? `${m} min` : m % 60 && m < 600 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${Math.round(m / 60)} h`;
}

/** The time on the clock, with the day when it is not today. */
export function clockAt(seconds: number, now: number): string {
  const d = new Date((now + seconds) * 1000);
  const t = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const days = Math.round((new Date(d).setHours(0, 0, 0, 0) - new Date(now * 1000).setHours(0, 0, 0, 0)) / 864e5);
  return days === 0 ? t : days === 1 ? `${t} tomorrow` : `${t} on ${d.toLocaleDateString([], { weekday: "long" })}`;
}

/** Both trainings together. Paused ones do not count towards the time, because nobody knows when they go on. */
export function sum(L: TrainingRun[]) {
  const open = L.filter((t) => t.state === "running" || t.state === "waiting");
  return {
    done: L.reduce((n, t) => n + t.done, 0),
    of: L.reduce((n, t) => n + t.of, 0),
    left: open.some((t) => t.left === null) ? null : open.reduce((n, t) => n + (t.left ?? 0), 0),
    state: open.length ? ("open" as const) : L.some((t) => t.state === "paused") ? ("paused" as const) : ("finished" as const),
  };
}

function say(t: TrainingRun, first: boolean): string {
  const loops = `${t.done} ${t.done === 1 ? "loop" : "loops"}`;
  if (t.state === "finished") return t.done ? `Finished. It stopped by itself after ${loops}.` : t.all ? "Finished." : "Finished. It learned the look; there are no graphics to make again.";
  if (t.state === "paused") return `Paused${t.left ? `, about ${about(t.left)} still to do` : ""}.`;
  if (t.left === null) return "Looking at the new videos first.";
  return t.state === "running" ? `Training now, about ${about(t.left)} left.` : first ? "Begins when nothing else is running." : `Goes on after that, about ${about(t.left)}.`;
}

/** How much of all training is done, and when the rest will be. */
export default function Progress({ x, onEnd, onSwitch }: { x: Going; onEnd: () => void; onSwitch: (who: TrainingRun["who"], on: boolean) => void }) {
  const now = useNow();
  const L = x.training ?? [];
  const s = sum(L);
  if (!L.length)
    return (
      <div className="flex flex-wrap items-center justify-between gap-x-10 gap-y-5" data-testid="train-status">
        <div>
          <h2 className="display text-[clamp(28px,3vw,40px)]">Give it something to learn from</h2>
          <p className="mt-2 text-white/75">Training begins by itself, takes two or three loops for each, and then stops.</p>
        </div>
      </div>
    );
  const p = s.of ? s.done / s.of : 1;
  const runs = L.some((t) => t.state === "running");
  return (
    <div data-testid="train-status">
      <div className="flex flex-wrap items-end justify-between gap-x-10 gap-y-3">
        <h2 className="display text-[clamp(30px,3.6vw,52px)] tabular-nums">
          {s.state === "finished" ? "All training is finished" : <>{s.done} of {s.of} loops done</>}
        </h2>
        <p className="text-[18px] tabular-nums lg:text-right" data-testid="train-left">
          {s.state === "paused" ? "Training is paused" : s.state === "finished" ? "Nothing is running. Add a reel or press Train again."
            : s.left === null ? "The time is known once the new videos were looked at" : <><b className="font-semibold">Done around {clockAt(s.left, now)}</b><span className="block text-white/75">about {about(s.left)} left</span></>}
        </p>
      </div>
      <div className="mt-5 flex h-7 gap-[3px]" role="progressbar" aria-label="All training" aria-valuemin={0} aria-valuemax={s.of} aria-valuenow={s.done} aria-valuetext={`${s.done} of ${s.of} loops`}>
        {s.of <= SEEN ? Array.from({ length: s.of }, (_, i) => (
          <span key={i} className={`flex-1 rounded-[4px] ${i < s.done ? "bg-mint" : i === s.done && runs ? "alive bg-sun" : "bg-white/15"}`} />
        )) : <span className="flex-1 overflow-hidden rounded-md bg-white/15"><span className="block h-full origin-left bg-mint transition-transform duration-700" style={{ transform: `scaleX(${p})` }} /></span>}
      </div>
      <ul className="mt-5 grid gap-3 lg:grid-cols-2">
        {L.map((t, i) => (
          <li key={t.who} className="flex items-center gap-4 rounded-2xl bg-raised px-5 py-4" data-testid={`run-${t.who}`}>
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-baseline justify-between gap-x-4"><b className="text-[18px] font-semibold">{WHO[t.who]}</b>{t.all > 0 && <span className="shrink-0 tabular-nums text-white/75">{t.ready} of {t.all} {t.who === "gemma" ? "videos" : "reels"}</span>}</p>
              <p className="mt-0.5 text-white/75">{say(t, i === 0 || L.slice(0, i).every((q) => q.state === "finished" || q.state === "paused"))}</p>
            </div>
            {t.state !== "finished" && (
              <button type="button" className={t.state === "paused" ? "go press !h-10 !px-4 !text-[16px]" : "btn press hover:bg-white/15"} aria-label={`${t.state === "paused" ? "Resume" : "Pause"} ${WHO[t.who]}`} onClick={() => onSwitch(t.who, t.state === "paused")}>
                {t.state === "paused" ? "Resume" : "Pause"}
              </button>
            )}
          </li>
        ))}
      </ul>
      <p className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 text-[15px] text-white/75">
        <button type="button" className="btn press text-white hover:bg-white/15" data-testid="end-training" onClick={onEnd}>{s.state === "finished" ? "Clear the trained videos" : "End training"}</button>
        {s.state === "finished" ? "Takes them off this page. What was learned stays." : "Stops it and takes the videos off this page. What was learned stays."}
      </p>
    </div>
  );
}
