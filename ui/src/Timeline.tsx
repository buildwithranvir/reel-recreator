import { memo, useRef } from "react";
import type { Player } from "./player";

export interface Bit {
  i: number;
  start: number;
  end: number;
  img?: string;
  text?: string;
  on?: boolean; // covered by a clip, or part of the edit
  changed?: boolean;
  gone?: boolean;
  label?: string;
}
export type Picked = { kind: "shot" | "word"; i: number } | null;

interface Props {
  shots: Bit[];
  words: Bit[];
  duration: number;
  picked: Picked;
  onPick: (p: Picked) => void;
  player: Player;
  onFile?: (shot: number, f: File | undefined) => void; // a video dropped on a shot
}

/** The whole reel across the width of the page. Drag anywhere to move through it; click a shot or word to choose it. */
function Timeline({ shots, words, duration, picked, onPick, player, onFile }: Props) {
  const track = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; moved: boolean; box: DOMRect } | null>(null);
  const at = (x: number, box: DOMRect) => ((x - box.left) / box.width) * duration;
  const pos = (b: Bit) => ({ left: `${(b.start / duration) * 100}%`, width: `max(3px, calc(${((b.end - b.start) / duration) * 100}% - 2px))` });
  const is = (kind: "shot" | "word", i: number) => picked?.kind === kind && picked.i === i;
  const choose = (kind: "shot" | "word", b: Bit) => {
    if (drag.current?.moved) return;
    player.pause();
    player.seek(b.start + 0.04);
    onPick({ kind, i: b.i });
  };

  if (!duration) return null;
  return (
    <div
      ref={track}
      data-testid="timeline"
      className="relative cursor-ew-resize touch-none select-none pt-4"
      onPointerDown={(e) => {
        if (e.button !== 0 || !track.current) return;
        drag.current = { x: e.clientX, moved: false, box: track.current.getBoundingClientRect() };
        if (!(e.target as HTMLElement).closest("button")) player.seek(at(e.clientX, drag.current.box));
      }}
      onPointerMove={(e) => {
        const d = drag.current;
        if (!d || !(e.buttons & 1)) return;
        if (!d.moved && Math.abs(e.clientX - d.x) < 4) return;
        if (!d.moved) {
          d.moved = true;
          player.pause();
          track.current?.setPointerCapture(e.pointerId);
        }
        player.seek(at(e.clientX, d.box));
      }}
      onClickCapture={(e) => {
        if (drag.current?.moved) e.stopPropagation();
        drag.current = null;
      }}
    >
      <div className="relative h-[68px]">
        {shots.map((s) => (
          <button
            key={s.i}
            type="button"
            data-testid="shot"
            aria-label={`Shot ${s.i + 1}${s.label ? `, ${s.label}` : ""}`}
            aria-pressed={is("shot", s.i)}
            onClick={() => choose("shot", s)}
            onDragOver={onFile && ((e) => e.preventDefault())}
            onDrop={
              onFile &&
              ((e) => {
                e.preventDefault();
                onFile(s.i, e.dataTransfer.files?.[0]);
              })
            }
            className={`absolute inset-y-0 overflow-hidden rounded-[5px] bg-[#d5d7de] ${is("shot", s.i) ? "z-10 ring-[3px] ring-blue" : "hover:brightness-110"}`}
            style={pos(s)}
          >
            {s.img && <img src={s.img} alt="" draggable={false} onError={(e) => (e.currentTarget.style.visibility = "hidden")} onLoad={(e) => (e.currentTarget.style.visibility = "")} width={120} height={68} className={`pointer-events-none h-full w-full object-cover ${s.on ? "" : "opacity-40 grayscale"}`} />}
            {s.changed && <span className="absolute inset-x-0 bottom-0 h-1.5 bg-blue" />}
            {s.label && <span className="absolute inset-x-0 bottom-0 truncate bg-blue px-1 text-[13px] font-semibold leading-5 text-white">{s.label}</span>}
          </button>
        ))}
      </div>
      {words.length > 0 && (
        <div className="relative mt-1.5 h-7">
          {words.map((w) => (
            <button
              key={w.i}
              type="button"
              data-testid="word"
              title={w.text}
              aria-label={`Caption: ${w.text}`}
              aria-pressed={is("word", w.i)}
              onClick={() => choose("word", w)}
              className={`absolute inset-y-0 overflow-hidden whitespace-nowrap rounded-[5px] px-1 text-left text-[13px] leading-7 ${
                is("word", w.i) ? "z-10 bg-blue text-white" : w.changed ? "bg-bluewash text-blue" : "bg-[#e6e7ec] hover:bg-[#d5d7de]"
              } ${w.gone ? "line-through opacity-50" : ""}`}
              style={pos(w)}
            >
              {w.text}
            </button>
          ))}
        </div>
      )}
      <div ref={player.head} className="pointer-events-none absolute inset-y-0 left-0 z-20 w-0.5 -translate-x-1/2 bg-now">
        <span className="absolute -left-[5px] top-0 h-3 w-3 rounded-full bg-now" />
      </div>
    </div>
  );
}

export default memo(Timeline);
