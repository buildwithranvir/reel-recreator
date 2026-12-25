import { useEffect, useState } from "react";
import { api, type Going } from "../api";

const GROUPS = [
  [null, [["videos", "#/", "My videos"]]],
  ["It learns from", [["reels", "#/editor/reels", "Reels"], ["creators", "#/editor/creators", "Long videos"]]],
  ["Set up", [["brand", "#/editor/brand", "My brand"], ["ai", "#/editor/ai", "The AI"]]],
  ["Copy a reel", [["recreate", "#/recreate", "Recreate"], ["train", "#/train", "Its training"]]],
] as const;
export type At = "videos" | "reels" | "creators" | "brand" | "ai" | "recreate" | "train";

/** The frame of every page: one menu, one line about what runs, and below the title one thing to do. */
export default function Shell({ at, title, about, action, children, ...rest }: { at: At; title: string; about?: string; action?: React.ReactNode } & Omit<React.HTMLAttributes<HTMLDivElement>, "title">) {
  const [open, setOpen] = useState(false); // the menu on a small screen
  useEffect(() => setOpen(false), [at]);
  return (
    <div className="room min-h-full lg:grid lg:grid-cols-[216px_minmax(0,1fr)]" {...rest}>
      <header className="bg-side px-5 py-4 lg:sticky lg:top-0 lg:flex lg:h-screen lg:flex-col lg:overflow-y-auto lg:px-4 lg:py-6">
        <div className="flex items-center justify-between gap-4 lg:px-3">
          <a href="#/" className="display text-[22px] lg:text-[25px]" translate="no">REEL <br className="max-lg:hidden" />RECREATOR</a>
          <button type="button" className="btn press lg:hidden" aria-expanded={open} aria-controls="menu" onClick={() => setOpen(!open)}>{open ? "Close" : "Menu"}</button>
        </div>
        <nav id="menu" aria-label="Main" className={`mt-5 space-y-5 lg:mt-8 lg:block ${open ? "" : "max-lg:hidden"}`}>
          {GROUPS.map(([name, L]) => (
            <div key={name ?? ""} role="group" aria-label={name ?? undefined}>
              {name && <p aria-hidden className="mb-1 px-3 text-[15px] text-soft">{name}</p>}
              {L.map(([k, href, label]) => (
                <a key={k} href={href} aria-current={k === at ? "page" : undefined} onClick={() => setOpen(false)}
                  className={`press block rounded-xl px-3 py-2 text-[17px] font-semibold ${k === at ? "bg-ink text-white" : "hover:bg-white/70"}`}>{label}</a>
              ))}
            </div>
          ))}
        </nav>
        <Now />
      </header>
      <main className="min-w-0 overflow-x-clip px-5 pb-16 pt-6 lg:px-8 lg:pt-7">
        <div className="mb-5 flex flex-wrap items-end justify-between gap-x-10 gap-y-3">
          <div className="min-w-0">
            <h1 className="display text-[clamp(32px,3vw,44px)]">{title}</h1>
            {about && <p className="mt-2.5 max-w-[68ch] text-[17px] text-soft">{about}</p>}
          </div>
          {action}
        </div>
        <div className="area">{children}</div>
      </main>
    </div>
  );
}

/** What the laptop does at this moment. The same line at the same place on every page. */
function Now() {
  const [x, setX] = useState<Going | null>(null);
  useEffect(() => {
    let live = true;
    const ask = () => !document.hidden && api.live().then((g) => live && setX(g)).catch(() => live && setX(null));
    ask();
    const t = window.setInterval(ask, 4000);
    return () => {
      live = false;
      window.clearInterval(t);
    };
  }, []);
  if (!x) return null;
  const v = x.jobs.find((j) => j.video);
  const far = v?.done == null ? null : Math.floor(v.done * 100);
  const say = v ? `Making your video${far === null ? "" : `, ${far}%`}` : x.jobs.filter((j) => j.id === "practice" || j.id === "coach").length === 2 ? "Two trainings are running" : x.jobs.length ? x.jobs[0].title : "Nothing is running";
  return (
    <a href={v ? "#/" : "#/editor/ai"} data-testid="now" className={`mt-4 items-center gap-2.5 text-[15px] tabular-nums underline-offset-4 hover:underline lg:mt-auto lg:flex lg:px-3 lg:pt-6 ${v ? "flex font-semibold" : "hidden text-soft"}`}>
      <span aria-hidden className={`h-2.5 w-2.5 shrink-0 rounded-full ${x.jobs.length ? "alive bg-[#12805a]" : "bg-ink/30"}`} />
      <span className="min-w-0 truncate">{say}</span>
    </a>
  );
}
