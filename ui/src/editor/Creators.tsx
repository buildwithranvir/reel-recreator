import { useRef, useState } from "react";
import { api, type Director, type ShelfItem, type Style } from "../api";
import { hasFiles, plain, Plus, time, type Act } from "./bits";
import { useFlip } from "./motion";

const PARTS = [
  ["graphic", "graphics", "bg-sun"],
  ["face", "their face", "bg-coral"],
  ["screen", "screen recordings", "bg-blue"],
  ["footage", "filmed clips", "bg-white"],
] as const;

/** Videos whose editing is studied, and what was measured in each. */
export default function Creators({ d, busy, onAdd, onChoose, act }: { d: Director; busy: string | null; onAdd: (f: File[]) => void; onChoose: () => void; act: Act }) {
  const [text, setText] = useState("");
  const [over, setOver] = useState(false);
  const box = useRef<HTMLUListElement>(null);
  useFlip(box);
  const open = d.links.filter((l) => l.state !== "done");
  return (
    <section aria-labelledby="creators-h">
      <div className="grid grid-cols-[minmax(0,1fr)] items-stretch gap-x-10 gap-y-6 rounded-[28px] bg-ink p-6 text-white lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] lg:p-8 on-ink">
        <div>
          <h2 id="creators-h" className="display text-[clamp(26px,2.8vw,38px)]">Whose editing do you like?</h2>
          <p className="mt-3 max-w-[52ch] text-white/75">Add long videos whose editing you love. Only their style is learned. Their footage and music are never used.</p>
          <form className="mt-6 flex gap-2" onSubmit={(e) => (e.preventDefault(), text.trim() && act(api.directorLinks(text).then(() => setText(""))))}>
            <input aria-label="Links to videos" data-testid="creator-link" spellCheck={false} className="h-12 min-w-0 flex-1 rounded-xl bg-white/15 px-4 text-white placeholder:text-white/70 focus:bg-white focus:text-ink" placeholder="Paste a YouTube link" value={text} onChange={(e) => setText(e.target.value)} />
            <button type="submit" className="go press" disabled={!text.trim()}>Add</button>
          </form>
          {open.map((l) => (
            <p key={l.url} className="come mt-3 break-words text-[15px] text-white/75" role="status">
              {l.state === "failed" ? <b className="font-semibold text-sun">{l.error ?? "Could not be downloaded."} </b> : "Downloading "}
              {l.url.replace(/^https?:\/\/(www\.)?/, "").slice(0, 60)}
            </p>
          ))}
        </div>
        <button type="button" data-testid="creators-drop" disabled={!!busy} onClick={onChoose}
          onDragOver={(e) => hasFiles(e) && (e.preventDefault(), setOver(true))} onDragLeave={() => setOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setOver(false);
            const f = [...e.dataTransfer.files];
            if (f.length && !busy) onAdd(f);
          }}
          className={`press flex min-h-[150px] w-full items-center justify-center gap-5 rounded-[20px] px-6 py-6 text-left ${over ? "bg-white text-ink" : "bg-white/12 hover:bg-white hover:text-ink"}`}>
          <Plus className="h-10 w-10 shrink-0" />
          <span><span className="display block text-[26px]">{busy ?? (over ? "Let go" : "Drop videos here")}</span>{!busy && <span className="mt-1.5 block max-w-[34ch]">or click to choose them. Chosen files stay where they are, dropped files are copied.</span>}</span>
        </button>
      </div>
      {d.creators.length > 0 ? (
        <>
          <ul ref={box} className="relative mt-8 grid grid-cols-1 gap-x-5 gap-y-9 sm:grid-cols-2 xl:grid-cols-3">
            {d.creators.map((c) => <Creator key={c.id} c={c} act={act} />)}
          </ul>
          <p className="mt-9 flex flex-wrap gap-x-6 gap-y-1">What fills the screen:{PARTS.map(([k, name, colour]) => <span key={k} className="flex items-center gap-2"><span aria-hidden className={`h-3 w-5 rounded-[3px] outline outline-ink/25 ${colour}`} />{name}</span>)}</p>
        </>
      ) : <p className="mt-8 max-w-[56ch] text-[18px]">No videos yet. Without any, your videos get a clean standard style.</p>}
    </section>
  );
}

function Creator({ c, act }: { c: ShelfItem; act: Act }) {
  const bad = c.missing || c.problem;
  return (
    <li data-flip={c.id} data-testid="shelf-item" className="min-w-0">
      <span className="relative block aspect-video overflow-hidden rounded-[14px] bg-ink">
        {c.ready && !bad && <img src={api.directorThumb("creators", c.id)} alt="" className="h-full w-full object-cover" loading="lazy" />}
        {!!c.seconds && <span className="absolute bottom-2 right-2 rounded bg-black/75 px-1.5 text-[14px] tabular-nums text-white">{time(c.seconds)}</span>}
      </span>
      {c.style && <Mix s={c.style} />}
      <div className="mt-2.5 flex items-baseline justify-between gap-4">
        <h3 className="min-w-0 truncate font-semibold" title={c.title ?? c.name}>{c.title ?? plain(c.name)}</h3>
        <button type="button" className="quiet shrink-0" aria-label={`Remove ${c.title ?? c.name}`}
          onClick={() => confirm(c.copied ? `Remove “${c.title ?? plain(c.name)}”? The copy in this app is deleted.` : `Remove “${c.title ?? plain(c.name)}” from the list? Your file stays where it is.`) && act(api.directorRemove("creators", c.id))}>
          Remove
        </button>
      </div>
      <p>{c.missing ? "The file was moved or deleted." : c.problem ?? (!c.ready ? "Looking at it…" : c.style ? style(c.style) : c.style === null ? "Its style is measured next, while nothing else runs." : "")}</p>
    </li>
  );
}

/** What was measured in a creator's video, as a person would say it. */
function style(s: Style): string {
  const most = PARTS.reduce((a, b) => (s.share[b[0]] > s.share[a[0]] ? b : a));
  return `Changes the picture every ${Math.round(s.cut_every)} s. ${Math.round(s.share[most[0]] * 100)}% is ${most[1]}.`;
}
function Mix({ s }: { s: Style }) {
  return (
    <span className="mt-2 flex h-2.5 gap-0.5 overflow-hidden rounded-[3px]" role="img" aria-label={PARTS.map(([k, name]) => `${Math.round(s.share[k] * 100)}% ${name}`).join(", ")}>
      {PARTS.filter(([k]) => s.share[k] >= 0.01).map(([k, , colour]) => <span key={k} className={`${colour} outline outline-ink/25 -outline-offset-1`} style={{ flex: `${s.share[k]} 0 0` }} />)}
    </span>
  );
}
