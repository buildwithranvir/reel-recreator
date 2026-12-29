import { useState } from "react";
import type { Act } from "./bits";

/** How far one tool is with a reel. */
export interface Trainee {
  name: string;
  loops: number;
  /** exactly so many were asked for; empty: it stops by itself after two or three */
  want?: number | null;
  finished: boolean;
  mark: number | null;
  begun?: number | null;
  /** why it cannot train on it */
  note?: string | null;
  /** it was looked at and learned from, and there is nothing in it to make again */
  only?: string;
}
export interface LoopItem {
  id: string;
  name: string;
  picture?: string;
  who: Trainee[];
}

const marks = (i: Trainee) => (i.note ? i.note : i.only ? i.only : i.mark == null ? "No mark yet" : i.begun != null && i.begun.toFixed(1) !== i.mark.toFixed(1) ? `${i.begun.toFixed(1)} to ${i.mark.toFixed(1)}` : i.mark.toFixed(1));

/** One dot for each loop. The third one is only for videos whose mark is not decent after two. */
function Dots({ i }: { i: Trainee }) {
  const of = i.finished ? i.loops : Math.max(i.want ?? 3, i.loops);
  const say = i.finished ? `Finished after ${i.loops} ${i.loops === 1 ? "loop" : "loops"}` : `${i.loops} of ${i.want ?? "2 to 3"} loops`;
  return (
    <span className="flex shrink-0 items-center gap-2.5 text-[15px] tabular-nums" title={say}>
      {of > 0 && of <= 10 && <span aria-hidden className="flex gap-1">{Array.from({ length: of }, (_, k) => <span key={k} className={`h-2.5 w-2.5 rounded-full ${k < i.loops ? "bg-[#12805a]" : !i.want && k === 2 ? "border-2 border-dashed border-ink/30" : "border-2 border-ink/35"}`} />)}</span>}
      <span className={i.finished ? "font-semibold" : "text-soft"}>{i.finished ? (i.loops || i.only ? "Finished" : "Not trained") : `${i.loops} of ${i.want ?? "2 to 3"}`}</span>
    </span>
  );
}

/** How often it trains on which videos. By itself it stops after two or three loops; or exactly the number that is chosen. */
export default function Loops({ L, of, go, away, act, busy }: { L: LoopItem[]; of: string; go: (ids: string[], loops: number | null) => Promise<unknown>; away?: (ids: string[]) => Promise<unknown>; act: Act; busy?: string }) {
  const [on, setOn] = useState<string[]>([]);
  const [n, setN] = useState("auto");
  if (!L.length) return null;
  const picked = L.filter((i) => on.includes(i.id)).map((i) => i.id);
  const all = picked.length === L.length;
  return (
    <div data-testid="loops">
      <ul className={`grid gap-2 ${L.length > 1 ? "xl:grid-cols-2" : ""}`}>
        {L.map((i) => (
          <li key={i.id}>
            <label className={`press flex cursor-pointer items-center gap-3 rounded-xl p-2 pr-4 has-[:focus-visible]:outline-3 has-[:focus-visible]:outline-offset-2 ${on.includes(i.id) ? "bg-side" : "bg-[#f1f6f3] hover:bg-side/70"}`}>
              <input type="checkbox" className="ml-1.5 h-5 w-5 shrink-0 accent-ink" checked={on.includes(i.id)} onChange={(e) => setOn(e.target.checked ? [...on, i.id] : on.filter((x) => x !== i.id))} />
              {i.picture ? <img src={i.picture} alt="" loading="lazy" className="h-12 w-12 shrink-0 rounded-lg bg-line object-cover" /> : <span aria-hidden className="h-12 w-12 shrink-0 rounded-lg bg-line" />}
              <span className="min-w-0 flex-1">
                <span className="block truncate font-semibold" title={i.name}>{i.name}</span>
                {i.who.map((w) => (
                  <span key={w.name} className="flex flex-wrap items-center justify-between gap-x-4 text-[15px] tabular-nums">
                    <span className="min-w-0 text-soft [overflow-wrap:anywhere]">{w.name}: {marks(w)}</span>
                    <Dots i={w} />
                  </span>
                ))}
              </span>
            </label>
          </li>
        ))}
      </ul>
      <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-3">
        <button type="button" className="quiet" onClick={() => setOn(all ? [] : L.map((i) => i.id))}>{all ? "Choose none" : "Choose all"}</button>
        <label className="flex items-center gap-2.5">Loops
          <select className="h-11 rounded-xl border-2 border-line bg-white px-3" value={n} onChange={(e) => setN(e.target.value)} data-testid="loops-number">
            <option value="auto">Auto, stops after 2 or 3</option>
            {Array.from({ length: 10 }, (_, k) => <option key={k} value={k + 1}>{k + 1}</option>)}
          </select>
        </label>
        <button type="button" className="go press hover:bg-ink hover:text-white disabled:bg-line disabled:text-soft disabled:hover:bg-line disabled:hover:text-soft" data-testid="loops-go" disabled={!picked.length} onClick={() => act(go(picked, n === "auto" ? null : Number(n)).then(() => setOn([])))}>
          {picked.length > 1 ? `Train again on ${picked.length} ${of}` : "Train again"}
        </button>
        {away && <button type="button" className="quiet" data-testid="loops-away" disabled={!picked.length} onClick={() => {
          const open = L.filter((i) => picked.includes(i.id) && i.who.some((w) => !w.finished)).length;
          if (!open || confirm(`Training on ${open === 1 ? "one of these is" : `${open} of these are`} not finished yet and ends now. What was learned so far stays. Remove from this page?`)) act(away(picked).then(() => setOn([])));
        }}>Remove from page</button>}
        <p className="text-[15px] text-soft" role="status">{busy ?? (picked.length ? "" : `Choose one or more ${of} first.`)}</p>
      </div>
    </div>
  );
}
