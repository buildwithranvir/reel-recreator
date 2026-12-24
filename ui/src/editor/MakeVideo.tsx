import { useEffect, useRef, useState } from "react";
import { api, type Brand, type Director, type ShelfItem, type VideoShape } from "../api";
import { hasFiles, plain, Plus, SHAPES, Tick, time, type Act } from "./bits";
import { useFlip } from "./motion";

export interface Choice {
  shapes: VideoShape[];
  subtitles: boolean;
  start: boolean;
  end: boolean;
}
const KEY = "reel-editor.screens";
/** The start and end screen stay as they were chosen last time. */
export function firstChoice(): Choice {
  let was: Partial<Choice> = {};
  try {
    was = JSON.parse(localStorage.getItem(KEY) ?? "{}") ?? {};
  } catch {
    /* nothing kept */
  }
  return { shapes: ["wide"], subtitles: true, start: was.start === true, end: was.end === true };
}
export function keepChoice(c: Choice) {
  try {
    localStorage.setItem(KEY, JSON.stringify({ start: c.start, end: c.end }));
  } catch {
    /* not allowed here: it is simply asked again */
  }
}

const LOOKS: Record<NonNullable<ShelfItem["shape"]>, string> = { wide: "wide", tall: "tall", square: "square" };

/** Your clips as one strip of film, what goes into the video, and the button. */
export default function MakeVideo({ d, act, busy, onAdd, onChoose, choice, setChoice, making }: {
  d: Director;
  act: Act;
  busy: string | null;
  onAdd: (f: File[]) => void;
  onChoose: () => void;
  choice: Choice;
  setChoice: (c: Choice) => void;
  making: string | null;
}) {
  const [over, setOver] = useState(false);
  const talking = d.clips.filter((c) => c.kind !== "extra");
  const extra = d.clips.filter((c) => c.kind === "extra");
  const usable = d.clips.filter((c) => c.kind === "talking" && !c.missing);
  const raw = usable.reduce((n, c) => n + (c.seconds ?? 0), 0);
  const flip = (s: VideoShape) => setChoice({ ...choice, shapes: choice.shapes.includes(s) ? choice.shapes.filter((x) => x !== s) : [...choice.shapes, s] });
  const why = making
    ? `“${making}” is being made. The next one can start when it is done.`
    : !usable.length
      ? "Add a clip of you talking first."
      : d.clips.some((c) => !c.ready)
        ? "Your new clips are still being looked at. This takes a moment."
        : !choice.shapes.length
          ? "Choose YouTube, Reels or both."
          : null;
  const drop = {
    onDragOver: (e: React.DragEvent) => hasFiles(e) && (e.preventDefault(), setOver(true)),
    onDragLeave: (e: React.DragEvent) => !e.currentTarget.contains(e.relatedTarget as Node) && setOver(false),
    onDrop: (e: React.DragEvent) => {
      e.preventDefault();
      setOver(false);
      const f = [...e.dataTransfer.files];
      if (f.length && !busy) onAdd(f);
    },
  };

  if (!d.clips.length)
    return (
      <section className="grid grid-cols-[minmax(0,1fr)] items-stretch gap-x-10 gap-y-7 p-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)] lg:p-8" aria-labelledby="make-h" data-testid="make" {...drop}>
        <div className="self-center py-2 lg:pl-4">
          <h2 id="make-h" className="display text-[clamp(34px,4.4vw,60px)]">Make your first video</h2>
          <ol className="mt-7 space-y-3 text-[18px]">
            {["Film yourself talking. Mistakes are fine", "Drop the clips here", "Press one button and wait", "Watch it, and say what to change"].map((s, i) => (
              <li key={s} className="flex items-center gap-3">
                <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-full text-[15px] font-semibold tabular-nums ${i ? "bg-white/15" : "bg-mint text-ink"}`}>{i + 1}</span>
                {s}
              </li>
            ))}
          </ol>
        </div>
        <button type="button" data-testid="clips-drop" disabled={!!busy} onClick={onChoose} className={`press flex min-h-[300px] flex-col items-center justify-center rounded-[20px] px-6 py-10 text-center text-ink lg:min-h-[min(60vh,520px)] ${over ? "bg-white" : "bg-sun hover:bg-white"}`}>
          <Plus className="h-20 w-20" />
          <span className="display mt-5 text-[clamp(28px,3.2vw,44px)]">{busy ?? (over ? "Let go" : "Drop your clips here")}</span>
          {!busy && <span className="mt-2 max-w-[38ch]">or click to choose them. Chosen files stay where they are, dropped files are copied.</span>}
        </button>
      </section>
    );

  return (
    <section className="@container p-5 pb-0 [&_button]:scroll-mb-32 [&_label]:scroll-mb-32 lg:p-8 lg:pb-0" aria-labelledby="make-h" data-testid="make" {...drop}>
      <h2 id="make-h" className="display text-[clamp(32px,3.4vw,46px)]">New video</h2>
      <p className={`mt-2 max-w-[68ch] text-white/75 ${usable.length ? "low:hidden" : ""}`}>
        {usable.length
          ? `You talk for ${time(raw)}. Pauses, mistakes and repeated lines are cut out, then graphics are added and the sound is evened out.`
          : "None of these clips has you talking in it. Add one that does."}
      </p>

      <Lane title="You talking" hint="In the order you say it. Leave your mistakes in: if you say a line three times, the best one is kept." L={talking} all={d.clips} act={act} big testid="talking"
        end={
          <button type="button" data-testid="clips-drop" disabled={!!busy} onClick={onChoose} title="Chosen files stay where they are, dropped files are copied"
            className={`press flex h-14 w-full shrink-0 items-center justify-center gap-2 rounded-lg @[640px]:h-[104px] @[640px]:w-[132px] @[640px]:flex-col @[640px]:gap-0 px-2 text-center font-semibold leading-tight ${over ? "bg-white text-ink" : "bg-white/12 hover:bg-white hover:text-ink"}`}>
            {busy ? <span className="text-[15px]" role="status">{busy}</span> : <><Plus className="h-6 w-6 @[640px]:mb-1.5 @[640px]:h-7 @[640px]:w-7" />{over ? "Let go" : "Add clips"}</>}
          </button>
        } />
      <Lane title="Extra clips" hint="Shown over your voice where they fit what you say." L={extra} all={d.clips} act={act} testid="extra"
        none="None yet. Film your laptop, your hands typing, or an AI tool on screen, and add it above." />

      <div className="mt-8 grid gap-x-8 gap-y-5 border-t border-white/15 pt-5 low:mt-4 low:pt-3 @[900px]:grid-cols-[auto_minmax(0,1fr)]">
        <fieldset>
          <legend className="title">Make it for</legend>
          <div className="mt-3 grid grid-cols-2 gap-2 @[600px]:max-w-[440px] @[900px]:w-[190px] @[900px]:grid-cols-1">
            {(["wide", "tall"] as const).map((s) => {
              const on = choice.shapes.includes(s);
              return (
                <button key={s} type="button" aria-pressed={on} data-testid={`shape-${s}`} onClick={() => flip(s)}
                  className={`press relative flex min-h-[62px] items-center gap-3 rounded-xl px-4 text-left ${on ? "bg-white text-ink" : "bg-white/10 hover:bg-white/20"}`}>
                  <span className="hidden h-10 w-12 place-items-center @[440px]:grid"><span className={`rounded-[5px] border-[2.5px] border-current ${s === "wide" ? "h-[27px] w-12" : "h-10 w-[23px]"}`} aria-hidden /></span>
                  <span className="leading-tight"><b className="block font-semibold">{SHAPES[s]}</b><span className={`tabular-nums ${on ? "text-soft" : "text-white/75"}`}>{s === "wide" ? "16:9" : "9:16"}</span></span>
                  <Box on={on} />
                </button>
              );
            })}
          </div>
        </fieldset>
        <fieldset className="min-w-0">
          <legend className="title">Put in the video</legend>
          <div className="mt-3 grid gap-2 @[640px]:grid-cols-3">
            <Option id="subtitles" name="Subtitles" say="Your words on the screen while you say them." on={choice.subtitles} set={(x) => setChoice({ ...choice, subtitles: x })}><SubtitlesMini accent={d.brand.accent} /></Option>
            <Option id="start" name="Start screen" say="An animated opening, made for this video." on={choice.start} set={(x) => setChoice({ ...choice, start: x })}><StartMini brand={d.brand} /></Option>
            <Option id="end" name="End screen" say="An animated ending that asks people to subscribe." on={choice.end} set={(x) => setChoice({ ...choice, end: x })}><EndMini brand={d.brand} /></Option>
          </div>
        </fieldset>
      </div>

      <div className="sticky bottom-0 z-20 mt-2 flex flex-wrap items-center gap-x-6 gap-y-1.5 -mx-5 rounded-b-[26px] bg-ink px-5 py-3 sm:py-5 low:py-3 lg:-mx-8 lg:px-8">
        <button type="button" className="go press h-14 rounded-2xl px-10 text-[20px]" data-testid="make-go" disabled={!!why} onClick={() => act(api.makeVideo(choice))}>Make it</button>
        <p className={`min-w-[220px] flex-1 text-white/75 ${why ? "" : "max-sm:text-[15px]"}`} role="status">{why ?? "It takes about 20 to 60 minutes. You can close this page while it works."}</p>
      </div>
    </section>
  );
}

function Box({ on }: { on: boolean }) {
  return (
    <span aria-hidden className={`absolute right-3 top-3 grid h-6 w-6 place-items-center rounded-md border-2 transition-colors duration-150 ${on ? "border-ink bg-ink text-white" : "border-white/50 text-transparent"}`}>
      <Tick className={`h-4 w-4 transition-transform duration-150 ease-(--ease-out-strong) ${on ? "" : "scale-50"}`} />
    </span>
  );
}

function Option({ id, name, say, on, set, children }: { id: string; name: string; say: string; on: boolean; set: (x: boolean) => void; children: React.ReactNode }) {
  return (
    <label className={`press relative flex min-h-[112px] cursor-pointer flex-wrap content-start items-center gap-x-3.5 gap-y-2.5 rounded-xl p-3 pr-11 has-[:focus-visible]:outline-3 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-white ${on ? "bg-white text-ink" : "bg-white/10 hover:bg-white/20"}`}>
      <input type="checkbox" className="sr-only" data-testid={`option-${id}`} checked={on} onChange={(e) => set(e.target.checked)} />
      <span className={`mini aspect-video w-[100px] shrink-0 rounded-md bg-[#1b1e2a] text-white transition-opacity ${on ? "" : "opacity-75"}`} aria-hidden>{children}</span>
      <b className="min-w-0 flex-1 font-semibold leading-snug">{name}</b>
      <span className={`-mr-8 w-full text-[15px] leading-snug ${on ? "text-soft" : "text-white/75"}`}>{say}</span>
      <Box on={on} />
    </label>
  );
}

/** Somebody talking, as simple as it gets. */
function Person() {
  return (
    <svg viewBox="0 0 116 65" className="inset-0 h-full w-full">
      <circle cx="58" cy="25" r="11" fill="#5b6178" />
      <path d="M34 65c0-16 10-25 24-25s24 9 24 25z" fill="#5b6178" />
    </svg>
  );
}
function SubtitlesMini({ accent }: { accent: string }) {
  return (
    <>
      <Person />
      {[["12%", "20%", "0ms"], ["35%", "30%", "160ms"], ["68%", "20%", "320ms"]].map(([left, width, wait], i) => (
        <span key={i} className="m-word bottom-[12%] h-[13%] rounded-[2px]" style={{ left, width, animationDelay: wait, background: i === 1 ? accent : "#fff" }} />
      ))}
    </>
  );
}
function StartMini({ brand }: { brand: Brand }) {
  return (
    <>
      <Person />
      <span className="m-door inset-0" style={{ background: brand.accent }} />
      <span className="m-rise left-[10%] top-[30%] h-[17%] w-[64%] rounded-[2px] bg-white" />
      <span className="m-rise left-[10%] top-[55%] h-[17%] w-[42%] rounded-[2px] bg-white" style={{ animationDelay: "470ms" }} />
    </>
  );
}
function EndMini({ brand }: { brand: Brand }) {
  const logo = brand.logos.light || brand.logos.dark;
  return (
    <>
      <span className="m-pop left-[39%] top-[12%] aspect-square w-[22%] overflow-hidden rounded-full bg-[#5b6178]">
        {logo > 0 && <img src={api.logoUrl(brand.logos.light ? "light" : "dark", logo)} alt="" className="h-full w-full object-cover" />}
      </span>
      <span className="m-tap inset-x-[18%] bottom-[14%] grid h-[28%] place-items-center rounded-full text-[11px] font-semibold leading-none text-white" style={{ background: "#e3261b" }}>Subscribe</span>
    </>
  );
}

/** One row of clips: as wide as they are long. Press one to change it, drag it or use the buttons to move it. */
function Lane({ title, hint, L, all, act, end, none, big = false, testid }: { title: string; hint: string; L: ShelfItem[]; all: ShelfItem[]; act: Act; end?: React.ReactNode; none?: string; big?: boolean; testid: string }) {
  const [sel, setSel] = useState<string | null>(null);
  const [moved, setMoved] = useState<string[] | null>(null); // the order while a clip is being moved, until the app has it too
  const held = useRef<string | null>(null);
  const box = useRef<HTMLOListElement>(null);
  const now = L.map((c) => c.id).join();
  useEffect(() => setMoved(null), [now]);
  const row = moved && moved.length === L.length && moved.every((id) => L.some((c) => c.id === id)) ? moved.map((id) => L.find((c) => c.id === id)!) : L;
  useFlip(box);
  const picked = row.find((c) => c.id === sel);
  const place = row.findIndex((c) => c.id === sel);
  const save = (ids: string[]) => {
    setMoved(ids);
    act(api.directorOrder("clips", big ? [...ids, ...all.filter((c) => c.kind === "extra").map((c) => c.id)] : [...all.filter((c) => c.kind !== "extra").map((c) => c.id), ...ids]).catch((e) => {
      setMoved(null);
      throw e;
    }));
  };
  const swap = (by: number) => {
    const ids = row.map((c) => c.id);
    [ids[place], ids[place + by]] = [ids[place + by], ids[place]];
    save(ids);
  };
  const under = (id: string) => {
    const me = held.current;
    if (!me || me === id) return;
    const ids = row.map((c) => c.id);
    const to = ids.indexOf(id);
    ids.splice(ids.indexOf(me), 1);
    ids.splice(to, 0, me);
    setMoved(ids);
  };
  return (
    <div className={big ? "mt-7 low:mt-4" : "mt-5 low:mt-3"}>
      <h3 className="title">{title}{L.length > 0 && <span className="font-normal text-white/75"> {time(L.reduce((n, c) => n + (c.missing ? 0 : (c.seconds ?? 0)), 0))}</span>}</h3>
      <p className={`mt-0.5 text-white/75 ${L.length || !none ? "" : "low:-mt-6 low:pl-28"}`}>{L.length || !none ? hint : none}</p>
      {(L.length > 0 || end) && (
        <div className="mt-3 flex flex-col gap-2 @[640px]:flex-row @[640px]:gap-1">
          <ol ref={box} data-testid={testid} className={`thin relative flex min-w-0 gap-1 overflow-x-auto p-1 -m-1 @[640px]:flex-1 ${big ? "strip" : ""}`}>
            {!L.length && <li className="grid h-[104px] flex-1 place-items-center rounded-lg border-2 border-dashed border-white/25 px-4 text-center text-white/75">No clip of you talking yet</li>}
            {row.map((c) => {
              const bad = c.missing || c.problem;
              const on = c.id === sel;
              return (
                <li key={c.id} data-flip={c.id} data-testid="shelf-item" style={{ flex: big ? `${Math.max(1, c.seconds ?? 1)} 0 118px` : `0 0 ${Math.min(260, Math.max(118, (c.seconds ?? 1) * 9))}px` }} className="min-w-0"
                  onDragOver={(e) => held.current && (e.preventDefault(), under(c.id))}
                  onDrop={(e) => held.current && (e.preventDefault(), e.stopPropagation())}>
                  <button type="button" aria-expanded={on} aria-label={`${c.name}, ${time(c.seconds)}`} title={c.name} draggable={row.length > 1}
                    onClick={() => setSel(on ? null : c.id)}
                    onDragStart={(e) => {
                      held.current = c.id;
                      e.dataTransfer.effectAllowed = "move";
                      e.dataTransfer.setData("text/plain", c.name);
                    }}
                    onDragEnd={() => {
                      held.current = null;
                      const ids = row.map((x) => x.id);
                      if (ids.join() !== now) save(ids);
                    }}
                    className={`press relative block w-full overflow-hidden rounded-lg bg-white/12 bg-repeat-x text-left ${big ? "h-[104px]" : "h-[72px]"} ${on ? "outline-3 outline-white" : "hover:brightness-115"}`}
                    style={c.ready && !bad ? { backgroundImage: `url("${api.directorThumb("clips", c.id)}")`, backgroundSize: "auto 100%" } : undefined}>
                    <span className={`absolute inset-x-0 bottom-0 flex items-baseline justify-between gap-2 px-2 py-1 text-[14px] ${bad ? "bg-[#c9261b] text-white" : "bg-ink/80"}`}>
                      <span className="truncate">{c.missing ? "File is gone" : c.problem ? "Has a problem" : c.ready ? plain(c.name) : "Looking at it…"}</span>
                      {c.ready && !bad && <span className="shrink-0 tabular-nums text-white/75">{time(c.seconds)}</span>}
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
          {end}
        </div>
      )}
      {picked && (
        <div key={picked.id} className="come mt-3 flex flex-wrap items-center gap-x-5 gap-y-2 rounded-lg bg-white/10 px-4 py-3" role="group" aria-label={`Change ${picked.name}`}>
          <p className="min-w-0 flex-1 basis-[240px] [overflow-wrap:anywhere]">
            <b className="font-semibold">{plain(picked.name)}</b>{" "}
            <span className={picked.missing || picked.problem ? "text-sun" : "text-white/75"}>
              {picked.missing ? "The file was moved or deleted." : (picked.problem ?? (picked.ready ? `${time(picked.seconds)}${picked.shape ? `, ${LOOKS[picked.shape]}` : ""}` : "Looking at it…"))}
            </span>
          </p>
          {big && row.length > 1 && (
            <span className="flex gap-5">
              <button type="button" className="quiet" disabled={!place} aria-label={`Move ${picked.name} earlier`} onClick={() => swap(-1)}>Earlier</button>
              <button type="button" className="quiet" disabled={place === row.length - 1} aria-label={`Move ${picked.name} later`} onClick={() => swap(1)}>Later</button>
            </span>
          )}
          {picked.kind && <button type="button" className="quiet" onClick={() => act(api.directorKind(picked.id, big ? "extra" : "talking"))}>{big ? "I don’t talk in it" : "I talk in it"}</button>}
          <button type="button" className="quiet" aria-label={`Remove ${picked.name}`}
            onClick={() => confirm(picked.copied ? `Remove “${picked.name}”? The copy in this app is deleted.` : `Remove “${picked.name}” from the list? Your file stays where it is.`) && act(api.directorRemove("clips", picked.id))}>
            Remove
          </button>
        </div>
      )}
    </div>
  );
}
