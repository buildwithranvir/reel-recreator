import { useState } from "react";
import { api, type Director } from "../api";
import { plain, Tick, time, type Act } from "./bits";

/** The reel that is made again with you in it. Without one the video gets its own ideas. */
export default function ReelPick({ d, act, on, set, busy, onChoose }: { d: Director; act: Act; on: string | null; set: (id: string | null) => void; busy: string | null; onChoose: () => void }) {
  const [text, setText] = useState("");
  const L = d.reels.filter((r) => !r.missing && !r.problem && !r.done);
  const open = d.links.filter((l) => l.state !== "done" && l.to === "reels");
  const send = () => text.trim() && act(api.directorLinks(text, "reels").then(() => setText("")));
  return (
    <div data-testid="reel-pick">
      <form className="@container flex flex-wrap gap-2" onSubmit={(e) => (e.preventDefault(), send())}>
        <input aria-label="Link to the reel" data-testid="like-link" spellCheck={false} placeholder="Paste the link of a reel" value={text} onChange={(e) => setText(e.target.value)}
          className="h-12 min-w-0 flex-[1_1_240px] rounded-xl bg-white/15 px-4 text-white placeholder:text-white/70 focus:bg-white focus:text-ink" />
        <button type="submit" className="btn press h-12 hover:bg-white/15" disabled={!text.trim()}>Get it</button>
        <button type="button" className="btn press h-12 hover:bg-white/15" disabled={!!busy} onClick={onChoose}>{busy ? "Adding…" : "Choose a file"}</button>
      </form>
      {open.map((l) => <p key={l.url} className="come mt-2 break-words text-[15px] text-white/75" role="status">{l.state === "failed" ? <b className="font-semibold text-sun">{l.error ?? "It could not be downloaded."} </b> : "Downloading "}{l.url.replace(/^https?:\/\/(www\.)?/, "").slice(0, 60)}</p>)}
      <p className="mt-2.5 text-[15px] text-white/75">{L.length ? "Say the same points as the reel, in your own words." : "Instagram, TikTok or YouTube. Without a reel, your video gets its own ideas."}</p>
      {L.length > 0 && <ul className="thin -m-1 mt-2 flex gap-2.5 overflow-x-auto p-1">
        <li className="shrink-0">
          <button type="button" aria-pressed={!on} onClick={() => set(null)} className={`press grid h-[150px] w-[92px] place-items-center rounded-lg px-2 text-center text-[15px] font-semibold leading-tight ${on ? "bg-white/10 hover:bg-white/20" : "bg-white text-ink"}`}>No reel, own ideas</button>
        </li>
        {L.map((r) => {
          const me = r.id === on;
          const name = r.title ?? plain(r.name);
          return (
            <li key={r.id} className="shrink-0">
              <button type="button" aria-pressed={me} aria-label={`Make “${name}” again`} title={name} disabled={!r.ready} onClick={() => set(me ? null : r.id)} data-testid="like-reel"
                className={`press relative block h-[150px] overflow-hidden rounded-lg bg-white/12 ${r.shape === "tall" ? "w-[84px]" : "w-[190px]"} ${me ? "outline-4 -outline-offset-4 outline-sun" : "hover:brightness-115"}`}>
                {r.ready ? <img src={api.directorThumb("reels", r.id)} alt="" className="h-full w-full object-cover" loading="lazy" /> : <span className="text-[14px]">Looking at it…</span>}
                {me && <span aria-hidden className="absolute right-2 top-2 grid h-7 w-7 place-items-center rounded-full bg-sun text-ink"><Tick className="h-4 w-4" /></span>}
                {!!r.seconds && <span className="absolute bottom-1.5 left-1.5 rounded bg-black/75 px-1.5 text-[14px] tabular-nums">{time(r.seconds)}</span>}
              </button>
            </li>
          );
        })}
      </ul>}
    </div>
  );
}
