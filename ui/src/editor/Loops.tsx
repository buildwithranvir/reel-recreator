import { useState } from "react";
import type { Act } from "./bits";

export interface LoopItem {
  id: string;
  name: string;
  loops: number;
  /** exactly so many were asked for; empty: it stops by itself after two or three */
  want?: number | null;
  finished: boolean;
  mark: number | null;
  begun?: number | null;
}

const say = (i: LoopItem) => {
  const mark = i.mark == null ? "" : i.begun != null && i.begun !== i.mark ? `, ${i.begun.toFixed(1)} to ${i.mark.toFixed(1)}` : `, ${i.mark.toFixed(1)}`;
  if (i.finished) return i.loops ? `Finished: ${i.loops} ${i.loops === 1 ? "loop" : "loops"}${mark}` : "Nothing in it to train on";
  return `${i.loops} of ${i.want ?? "2 to 3"} loops${mark}`;
};

/** How often it trains on which videos. By itself it stops after two or three loops; or exactly the number that is chosen. */
export default function Loops({ L, of, go, act, busy }: { L: LoopItem[]; of: string; go: (ids: string[], loops: number | null) => Promise<unknown>; act: Act; busy?: string }) {
  const [on, setOn] = useState<string[]>([]);
  const [n, setN] = useState("auto");
  if (!L.length) return null;
  const picked = L.filter((i) => on.includes(i.id)).map((i) => i.id);
  const all = picked.length === L.length;
  return (
    <div data-testid="loops">
      <ul className="border-t-2 border-line">
        {L.map((i) => (
          <li key={i.id} className="border-b-2 border-line">
            <label className="flex cursor-pointer items-center gap-3 py-2.5">
              <input type="checkbox" className="h-5 w-5 shrink-0 accent-ink" checked={on.includes(i.id)} onChange={(e) => setOn(e.target.checked ? [...on, i.id] : on.filter((x) => x !== i.id))} />
              <span className="min-w-0 flex-1 truncate" title={i.name}>{i.name}</span>
              <span className="shrink-0 text-[15px] tabular-nums text-soft">{say(i)}</span>
            </label>
          </li>
        ))}
      </ul>
      <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-3">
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
        <p className="text-[15px] text-soft" role="status">{busy ?? (picked.length ? "" : `Choose one or more ${of} first.`)}</p>
      </div>
    </div>
  );
}
