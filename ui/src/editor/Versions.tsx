import { api, type MadeVideo } from "../api";
import { clock, day, Tick, useShot, type Act } from "./bits";

/** Everything made from the same clips, oldest first. One is kept as the main one, the others go. */
export default function Versions({ v, all, act, pick }: { v: MadeVideo; all: MadeVideo[]; act: Act; pick: (id: string) => void }) {
  const L = all.filter((x) => x.set && x.set === v.set).sort((a, b) => a.made - b.made);
  if (L.length < 2) return null;
  const others = L.filter((x) => x.id !== v.id);
  const making = others.some(running);
  const name = (x: MadeVideo) => `Version ${L.indexOf(x) + 1}`;
  const keep = () => {
    const list = others.map((x) => `${name(x)}: “${x.name}”, ${x.files.length ? clock(x.seconds ?? 0) : "not finished"}`).join("\n");
    if (confirm(`Keep ${name(v)} as your main reel and delete the other ${others.length === 1 ? "one" : others.length}?\n\n${list}\n\nYour clips stay. This cannot be undone.`))
      act(api.videoKeep(v.id, others.map((x) => x.id)));
  };
  return (
    <section className="mt-3 rounded-[20px] bg-raised p-5 lg:p-6" aria-labelledby="versions-h" data-testid="versions">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
        <div>
          <h3 id="versions-h" className="title">{L.length} versions of this reel</h3>
          <p className="mt-1 text-white/75">Press one to watch it, then keep the best.</p>
        </div>
        <button type="button" className="go press" disabled={making} onClick={keep} data-testid="keep">Keep {name(v)}</button>
      </div>
      <ul className="thin -mx-1 mt-4 flex gap-4 overflow-x-auto p-1">
        {L.map((x) => <One key={x.id} x={x} name={name(x)} on={x.id === v.id} pick={() => pick(x.id)} />)}
      </ul>
      {making && <p className="mt-3 text-white/75">One version is still being made. You can choose when it is done.</p>}
    </section>
  );
}

const running = (x: MadeVideo) => x.state === "working" || x.state === "waiting";

function One({ x, name, on, pick }: { x: MadeVideo; name: string; on: boolean; pick: () => void }) {
  const film = !running(x) && x.files.length > 0;
  const shot = useShot(x, film ? x.files[0] : undefined);
  return (
    <li className="w-[118px] shrink-0">
      <button type="button" aria-pressed={on} onClick={pick} className="press block w-full text-left">
        <span className={`relative grid aspect-[9/16] place-items-center overflow-hidden rounded-xl bg-ink text-center font-semibold leading-tight ${on ? "outline-[3px] outline-offset-2 outline-sun" : "hover:brightness-115"}`}>
          {shot ? <img src={shot} alt="" draggable={false} className="h-full w-full object-cover" /> : <span className="px-2 text-[15px]">{running(x) ? `Being made, ${Math.floor(x.done * 100)}%` : film ? "" : "Not finished"}</span>}
          {on && <span aria-hidden className="absolute right-2 top-2 grid h-7 w-7 place-items-center rounded-full bg-sun text-ink"><Tick className="h-4 w-4" /></span>}
          {film && !!x.seconds && <span className="absolute bottom-1.5 right-1.5 rounded bg-black/75 px-1.5 text-[14px] tabular-nums">{clock(x.seconds)}</span>}
        </span>
        <span className="mt-2 block font-semibold leading-tight">{name}</span>
        <span className="block text-[14px] text-white/75">{day(x.made)}</span>
      </button>
    </li>
  );
}
