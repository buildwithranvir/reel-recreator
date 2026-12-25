import { useRef } from "react";
import { type MadeVideo } from "../api";
import { clock, day, Plus, useShot } from "./bits";
import { useFlip } from "./motion";

/** Everything that can stand on the stage: a new video, the one being made, and the finished ones. */
export default function Rack({ videos, on, fresh, pick }: { videos: MadeVideo[]; on: string; fresh: string[]; pick: (id: string, from: HTMLElement | null) => void }) {
  const box = useRef<HTMLUListElement>(null);
  useFlip(box);
  return (
    <nav aria-label="Videos" className="min-w-0 xl:sticky xl:top-4 xl:-ml-1.5 xl:-mt-1.5">
      <ul ref={box} data-testid="made" className="thin relative -mx-5 flex gap-3 overflow-x-auto px-5 py-1.5 xl:mx-0 xl:max-h-[calc(100vh-32px)] xl:flex-col xl:gap-4 xl:overflow-y-auto xl:px-1.5">
        <li data-flip="new" className="w-[132px] shrink-0 xl:w-auto">
          <button type="button" data-testid="new-video" aria-current={on === "new" || undefined} onClick={() => pick("new", null)}
            className={`press flex aspect-video w-full flex-col items-center justify-center gap-1.5 rounded-xl bg-white font-semibold hover:bg-sun ${on === "new" ? "outline-[3px] outline-offset-2 outline-ink" : ""}`}>
            <Plus className="h-7 w-7" />New video
          </button>
        </li>
        {videos.map((v) => <Tile key={v.id} v={v} on={on === v.id} fresh={fresh.includes(v.id)} pick={pick} />)}
      </ul>
    </nav>
  );
}

function Tile({ v, on, fresh, pick }: { v: MadeVideo; on: boolean; fresh: boolean; pick: (id: string, from: HTMLElement | null) => void }) {
  const working = v.state === "working" || v.state === "waiting";
  const film = !working && v.files.length > 0;
  const shot = useShot(v, film ? v.files[0] : undefined);
  const pic = useRef<HTMLSpanElement>(null);
  const p = Math.floor(v.done * 100);
  return (
    <li data-flip={v.id} className="w-[132px] shrink-0 xl:w-auto">
      <button type="button" aria-current={on || undefined} title={v.name} onClick={() => pick(v.id, film ? pic.current : null)} className="press block w-full text-left">
        <span ref={pic} className={`relative block aspect-video overflow-hidden rounded-xl bg-ink text-white ${on ? "outline-[3px] outline-offset-2 outline-ink" : ""}`}>
          {shot && <img src={shot} alt="" draggable={false} className="come h-full w-full object-cover" />}
          {film && v.seconds && <span className="absolute bottom-1.5 right-1.5 rounded bg-black/75 px-1.5 text-[14px] tabular-nums">{clock(v.seconds)}</span>}
          {fresh && <span className="absolute left-1.5 top-1.5 rounded bg-sun px-1.5 text-[14px] font-semibold text-ink">Ready</span>}
          {working && (
            <>
              <span className="display absolute inset-0 grid place-items-center text-[30px] tabular-nums">{p}%</span>
              <span aria-hidden className="absolute inset-x-0 bottom-0 h-1.5 bg-white/20"><span className="block h-full origin-left bg-sun transition-transform duration-700 ease-(--ease-out-strong)" style={{ transform: `scaleX(${v.done})` }} /></span>
            </>
          )}
          {!working && !film && <span className="absolute inset-0 grid place-items-center px-2 text-center text-[15px] font-semibold leading-tight">{v.state === "failed" ? "Not finished" : `Stopped at ${p}%`}</span>}
        </span>
        <span className="mt-1.5 block truncate font-semibold leading-tight">{v.name}</span>
        <span className="block truncate text-[14px] text-ink/75">{working ? "Being made" : day(v.made)}</span>
      </button>
    </li>
  );
}
