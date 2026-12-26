import { useRef, useState } from "react";
import { api, type Director, type ShelfItem, type Style } from "../api";
import { hasFiles, plain, time, type Act } from "./bits";
import { useFlip } from "./motion";

const PARTS = [
  ["graphic", "graphics", "bg-sun"],
  ["face", "their face", "bg-coral"],
  ["screen", "screen recordings", "bg-blue"],
  ["footage", "filmed clips", "bg-white"],
] as const;

const SAYS = {
  creators: { hold: "Paste a YouTube link", label: "Links to videos", empty: "Add the first video you love the editing of. Your wide videos follow its style." },
  reels: { hold: "Paste reel links from Instagram, TikTok or YouTube, one per line", label: "Links to reels", empty: "Add the first reel you love. Your upright videos follow its style." },
};

/** Videos whose editing is studied, and what was measured in each. Reels and long videos are kept apart: they are made differently. */
export default function Creators({ to, d, busy, onAdd, onChoose, act }: { to: "creators" | "reels"; d: Director; busy: string | null; onAdd: (f: File[]) => void; onChoose: () => void; act: Act }) {
  const [text, setText] = useState("");
  const [over, setOver] = useState(false);
  const box = useRef<HTMLUListElement>(null);
  useFlip(box);
  const open = d.links.filter((l) => l.state !== "done" && l.to === to);
  const [L, say, tall] = [d[to].filter((c) => !c.old), SAYS[to], to === "reels"];
  const send = () => text.trim() && act(api.directorLinks(text, to).then(() => setText("")));
  const learned = L.filter((c) => c.learned).length;
  const grid = `grid gap-x-5 gap-y-9 ${tall ? "grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 2xl:grid-cols-6" : "grid-cols-1 sm:grid-cols-2 xl:grid-cols-3"}`;
  const look = "min-w-0 flex-1 rounded-xl bg-white/15 px-4 text-white placeholder:text-white/70 focus:bg-white focus:text-ink";
  return (
    <section onDragOver={(e) => hasFiles(e) && (e.preventDefault(), setOver(true))} onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget as Node) && setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        const f = [...e.dataTransfer.files];
        if (f.length && !busy) onAdd(f);
      }}>
      <nav aria-label="What it learns from" className="mb-5 flex gap-2">
        {([["reels", "Reels"], ["creators", "YouTube videos"]] as const).map(([k, name]) => (
          <a key={k} href={`#/editor/${k}`} aria-current={k === to ? "page" : undefined} className={`press rounded-xl px-4 py-2 font-semibold ${k === to ? "bg-ink text-white" : "bg-white hover:bg-white/70"}`}>{name} <span className="font-normal tabular-nums opacity-75">{d[k].filter((c) => !c.old).length || ""}</span></a>
        ))}
      </nav>
      <div className={`on-ink rounded-[26px] bg-ink p-5 text-white lg:p-7 ${over ? "outline-4 -outline-offset-4 outline-sun" : ""}`}>
        <form className="flex items-start gap-2" onSubmit={(e) => (e.preventDefault(), send())}>
          {tall ? <textarea aria-label={say.label} data-testid="reel-links" spellCheck={false} rows={3} className={`${look} py-3`} placeholder={say.hold} value={text} onChange={(e) => setText(e.target.value)} />
            : <input aria-label={say.label} data-testid="creator-link" spellCheck={false} className={`${look} h-12`} placeholder={say.hold} value={text} onChange={(e) => setText(e.target.value)} />}
          <button type="submit" className="go press" disabled={!text.trim()}>Add</button>
        </form>
        <p className="mt-3 text-white/75" role="status">
          {busy ?? (over ? "Let go to add them." : <>Or drop files here, or <button type="button" data-testid={`${to}-drop`} className="link text-white" onClick={onChoose}>choose them on this laptop</button>.</>)}
        </p>
        {open.map((l) => (
          <p key={l.url} className="come mt-3 break-words text-[15px] text-white/75" role="status">
            {l.state === "failed" ? <b className="font-semibold text-sun">{l.error ?? "Could not be downloaded."} </b> : "Downloading "}
            {l.url.replace(/^https?:\/\/(www\.)?/, "").slice(0, 60)}
          </p>
        ))}
      </div>
      {L.length > 0 ? (
        <>
          <div className="mt-8 flex flex-wrap items-baseline justify-between gap-x-10 gap-y-2">
            <p role="status">{learned === L.length ? `It has learned from ${L.length === 1 ? "this one" : `all ${L.length}`}.` : `It has learned from ${learned} of ${L.length}. ${d.learning?.on ? "The rest follow while no video is being made." : "Training is off: switch it on under Training, or the rest is not studied."}`}</p>
            <p className="flex flex-wrap gap-x-5 gap-y-1 text-[15px] text-soft">What fills the screen:{PARTS.map(([k, name, colour]) => <span key={k} className="flex items-center gap-2"><span aria-hidden className={`h-3 w-5 rounded-[3px] outline outline-ink/25 ${colour}`} />{name}</span>)}</p>
          </div>
          <ul ref={box} className={`relative mt-5 ${grid}`}>
            {L.map((c) => <Creator key={c.id} to={to} c={c} act={act} />)}
          </ul>
        </>
      ) : (
        <div className="mt-8">
          <p className="text-[18px]">{say.empty}</p>
          <div aria-hidden className={`mt-5 grid gap-x-5 ${tall ? "grid-cols-3 lg:grid-cols-5" : "grid-cols-2 lg:grid-cols-3"}`}>
            {Array.from({ length: tall ? 5 : 3 }, (_, i) => <span key={i} className={`${tall ? "aspect-[9/16] max-h-[300px] w-full" : "aspect-video"} rounded-[14px] border-2 border-dashed border-ink/25 ${i >= (tall ? 3 : 2) ? "max-lg:hidden" : ""}`} style={{ opacity: 1 - i * (tall ? 0.18 : 0.3) }} />)}
          </div>
        </div>
      )}
    </section>
  );
}

function Creator({ to, c, act }: { to: "creators" | "reels"; c: ShelfItem; act: Act }) {
  const bad = c.missing || c.problem;
  return (
    <li data-flip={c.id} data-testid="shelf-item" className="min-w-0">
      <span className={`relative block overflow-hidden ${to === "reels" ? "aspect-[9/16]" : "aspect-video"} rounded-[14px] bg-ink`}>
        {c.ready && !bad && <img src={api.directorThumb(to, c.id)} alt="" className="h-full w-full object-cover" loading="lazy" />}
        {!!c.seconds && <span className="absolute bottom-2 right-2 rounded bg-black/75 px-1.5 text-[14px] tabular-nums text-white">{time(c.seconds)}</span>}
      </span>
      {c.style && <Mix s={c.style} />}
      <div className="mt-2.5 flex items-baseline justify-between gap-4">
        <h2 className="min-w-0 truncate font-semibold" title={c.title ?? c.name}>{c.title ?? plain(c.name)}</h2>
        <button type="button" className="quiet shrink-0" aria-label={`Remove ${c.title ?? c.name}`}
          onClick={() => confirm(c.copied ? `Remove “${c.title ?? plain(c.name)}”? The copy in this app is deleted.` : `Remove “${c.title ?? plain(c.name)}” from the list? Your file stays where it is.`) && act(api.directorRemove(to, c.id))}>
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
