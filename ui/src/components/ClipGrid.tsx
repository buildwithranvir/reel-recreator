import { useRef, useState } from "react";
import { api, ApiError, type ApiErrorBody, type Clip } from "../api";

interface Props {
  clips: Clip[] | null;
  off?: Set<string>;
  onToggle?: (id: string) => void;
  onRemove?: (c: Clip) => void;
  onAdded: () => void;
  onError: (e: ApiErrorBody | null) => void;
}

/** The user's clips, with a tile to add more. Clips can be dropped anywhere on the grid. */
export default function ClipGrid({ clips, off, onToggle, onRemove, onAdded, onError }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(0);
  const [drag, setDrag] = useState(false);

  async function add(files: FileList | null) {
    if (!files?.length) return;
    onError(null);
    const list = Array.from(files);
    setBusy(list.length);
    for (const f of list) {
      const fd = new FormData();
      fd.append("files", f);
      try {
        await api.addClips(fd);
      } catch (e) {
        onError(e instanceof ApiError ? e.body : { code: "network", message: `${f.name} could not be added.`, fix: "Try again." });
      }
      setBusy((n) => n - 1);
    }
    onAdded();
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
        add(e.dataTransfer.files);
      }}
      className={`grid grid-cols-3 gap-4 rounded-[3px] sm:grid-cols-4 lg:grid-cols-5 ${drag ? "ring-2 ring-go ring-offset-4 ring-offset-neutral-950" : ""}`}
    >
      {clips?.map((c) => {
        const use = !off?.has(c.id);
        return (
          <div key={c.id} className="group relative">
            <button
              type="button"
              data-testid="clip"
              title={c.name}
              aria-label={c.name}
              aria-pressed={onToggle ? use : undefined}
              disabled={!onToggle}
              onClick={() => onToggle?.(c.id)}
              className={`block aspect-[4/3] w-full overflow-hidden rounded-[3px] bg-neutral-900 transition-opacity ${use ? "" : "opacity-35"} ${onToggle && use ? "ring-2 ring-go" : ""}`}
            >
              <img src={api.clipThumb(c.id)} alt="" loading="lazy" className="h-full w-full object-cover" />
            </button>
            {onToggle && use && (
              <span className="pointer-events-none absolute right-1.5 top-1.5 grid h-5 w-5 place-items-center rounded-full bg-go text-ink">
                <svg viewBox="0 0 12 12" className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                  <path d="m2.5 6.5 2.3 2.3 4.7-5.3" />
                </svg>
              </span>
            )}
            {onRemove && (
              <div className="mt-1.5 flex items-center justify-between gap-2 text-xs">
                <span className="truncate text-neutral-400">{c.name}</span>
                {c.removable && (
                  <button className="text-neutral-400 hover:text-red-300" onClick={() => onRemove(c)}>
                    Delete
                  </button>
                )}
              </div>
            )}
          </div>
        );
      })}
      <button
        type="button"
        disabled={busy > 0}
        onClick={() => input.current?.click()}
        className="flex aspect-[4/3] w-full flex-col items-center justify-center gap-1 rounded-[3px] border-2 border-dashed border-neutral-700 p-2 text-center text-[13px] text-neutral-300 hover:border-go hover:text-white"
      >
        {busy > 0 ? (
          `Adding ${busy}…`
        ) : (
          <>
            <span className="text-xl leading-none">+</span>
            Add clips
          </>
        )}
      </button>
      <input ref={input} data-testid="clip-input" type="file" multiple accept="video/*" className="hidden" onChange={(e) => add(e.target.files)} />
    </div>
  );
}
