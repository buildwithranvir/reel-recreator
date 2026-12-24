import { useCallback, useEffect, useRef, useState } from "react";
import { api, netError, type ApiErrorBody, type Brand, type Director, type Learning, type Shelf, type ShelfItem, type Schooling, type Style } from "./api";
import Problem from "./components/Problem";
import Top from "./components/Top";
import MakeVideo from "./editor/MakeVideo";

const time = (s: number | null) => (s == null ? "" : s < 60 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`);
const total = (L: ShelfItem[]) => time(L.reduce((n, x) => n + (x.seconds ?? 0), 0));
/** What was measured in a creator's video, as a person would say it. */
function style(s: Style): string {
  const most = (["graphic", "face", "screen", "footage"] as const).reduce((a, b) => (s.share[b] > s.share[a] ? b : a));
  const what = { graphic: "graphics", face: "their face", screen: "screen recordings", footage: "filmed clips" }[most];
  return `Changes the picture every ${Math.round(s.cut_every)} s. ${Math.round(s.share[most] * 100)}% is ${what}.`;
}
const SHAPE = { wide: "wide", tall: "tall", square: "square" };

/** Raw clips in, an edited video out. This page holds what it works with: clips, creators, brand. */
export default function ReelEditor() {
  const [d, setD] = useState<Director | null>(null);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const [adding, setAdding] = useState<{ to: Shelf; text: string } | null>(null);

  const load = useCallback(() => api.director().then(setD).catch((e) => setErr(netError(e))), []);
  const waiting = !!d && (d.videos.some((v) => v.state === "working") || [...d.clips, ...d.creators].some((x) => !x.ready) || d.links.some((l) => l.state === "waiting" || l.state === "getting"));
  const training = !!d?.learning?.working;
  useEffect(() => {
    load();
    const t = window.setInterval(load, waiting ? 1200 : training ? 2500 : 6000);
    return () => window.clearInterval(t);
  }, [load, waiting, training]);

  const act = (p: Promise<unknown>) => (setErr(null), p.then(load).catch((e) => setErr(netError(e))));

  async function add(to: Shelf, files: File[]) {
    setErr(null);
    for (const [k, f] of files.entries()) {
      setAdding({ to, text: files.length > 1 ? `Adding ${k + 1} of ${files.length}…` : "Adding it…" });
      const fd = new FormData();
      fd.append("files", f);
      try {
        await api.directorAdd(to, fd);
      } catch (e) {
        setErr(netError(e));
      }
      await load();
    }
    setAdding(null);
  }
  async function choose(to: Shelf) {
    setAdding({ to, text: "Choose them in the window that opened" });
    await act(api.directorChoose(to));
    setAdding(null);
  }
  const busy = (to: Shelf) => (adding?.to === to ? adding.text : null);

  return (
    <div className="min-h-full bg-mint" onDragOver={(e) => e.preventDefault()} onDrop={(e) => e.preventDefault()}>
      <Top tone="light" at="editor" />
      <Problem error={err} onClose={() => setErr(null)} />
      <main className="px-5 pb-16 pt-6 lg:px-10">
        <div className="flex flex-wrap items-end justify-between gap-x-10 gap-y-3">
          <h1 className="display huge">Reel Editor</h1>
          <p className="max-w-[46ch] pb-1 text-[17px]">
            You record. It cuts your clips together and adds subtitles, B-roll and motion graphics, for YouTube and for Reels.
          </p>
        </div>

        {d && (
          <>
            <MakeVideo d={d} act={act} />
            <div className="mt-6 grid items-start gap-6 lg:grid-cols-[minmax(0,1.55fr)_minmax(0,1fr)]">
              <MyClips clips={d.clips} busy={busy("clips")} onAdd={(f) => add("clips", f)} onChoose={() => choose("clips")} act={act} />
              <Creators d={d} busy={busy("creators")} onAdd={(f) => add("creators", f)} onChoose={() => choose("creators")} act={act} />
            </div>
            {d.learning && <Practice l={d.learning} act={act} />}
            <MyBrand brand={d.brand} onError={setErr} onSaved={(b) => setD((x) => x && { ...x, brand: b })} />
          </>
        )}
      </main>
    </div>
  );
}

/** The tool studies and practises on its own while the computer is free. */
function Practice({ l, act }: { l: Learning; act: (p: Promise<unknown>) => void }) {
  const [open, setOpen] = useState(false);
  const rules = [...(l.train?.rules ?? []), ...l.notes.full, ...l.notes.beside];
  const state = !l.on ? "Practice is off." : l.waiting ? "Waiting until your video is done." : l.working ? (l.now.what ?? "Starting…") : "Starting…";
  return (
    <section className="mt-6 rounded-[28px] bg-white p-6 lg:p-8" aria-labelledby="practice-h" data-testid="practice">
      <div className="flex flex-wrap items-start justify-between gap-x-10 gap-y-4">
        <div className="min-w-0 max-w-[62ch]">
          <h2 id="practice-h" className="display text-[34px]">Getting better</h2>
          <p className="mt-2 text-soft">It trains on the videos you like while your laptop is free: it designs their moments itself, compares, and keeps only what makes its next designs better. It also learns from every video it makes and from everything you change. When you start a video, practice stops at once.</p>
          {!l.train?.progress && <p className="mt-4 text-[17px]" role="status"><b>{state}</b>{l.on && l.working && l.now.about ? ` ${l.now.about}` : ""}</p>}
        </div>
        <button type="button" onClick={() => act(api.learning(!l.on))} aria-pressed={l.on} className={`rounded-full px-7 py-3.5 text-[17px] font-semibold ${l.on ? "bg-ink text-white hover:bg-ink/85" : "bg-sun text-ink hover:bg-mint"}`}>
          {l.on ? "Stop practising" : "Start practising"}
        </button>
      </div>
      {l.train?.progress && <Running p={l.train.progress} on={l.on} waiting={l.waiting} live={l.working ? l.now : {}} />}
      <dl className="mt-6 grid grid-cols-2 gap-x-8 gap-y-4 sm:grid-cols-4">
        {([["Practice designs", l.practised + (l.train?.rounds ?? 0)], ["Good ones kept as examples", l.good], ["Creators studied", l.studied], ["Videos learned from", l.videos]] as const).map(([k, n]) => (
          <div key={k}><dd className="display text-[34px]">{n}</dd><dt className="text-soft">{k}</dt></div>
        ))}
      </dl>
      {l.before !== null && l.after !== null && <p className="mt-5">Mistakes in a first try: {l.before} at the beginning, {l.after} now.</p>}
      {l.train && l.train.rounds > 0 && <Exams t={l.train} />}
      {(rules.length > 0 || l.mistakes.length > 0 || l.wishes.length > 0) && (
        <>
          <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="mt-5 font-semibold underline underline-offset-4">{open ? "Hide what it learned" : "See what it learned"}</button>
          {open && (
            <div className="mt-4 grid gap-8 lg:grid-cols-3">
              <Learned title="Rules it follows" L={rules} />
              <Learned title="From its own mistakes" L={l.mistakes.map((m) => m.do)} />
              <Learned title="From you" L={l.wishes} />
            </div>
          )}
        </>
      )}
    </section>
  );
}

/** What it trains right now, how far it is, and what follows. */
function Running({ p, on, waiting, live }: { p: NonNullable<Schooling["progress"]>; on: boolean; waiting: boolean; live: Learning["now"] }) {
  const n = on && !waiting ? p.now : null;
  const left = (s: number) => (s < 60 ? "less than a minute left" : `about ${Math.round(s / 60)} min left`);
  return (
    <div className="mt-6 grid gap-x-10 gap-y-6 rounded-[22px] bg-ink p-6 text-white lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]" data-testid="running">
      <div className="min-w-0">
        <h3 className="text-[15px] text-white/70">Training now</h3>
        <p className="mt-1 break-words text-[21px] font-semibold leading-snug" role="status">
          {n ? n.title : !on ? "Training is off" : waiting ? "Waiting until your video is done" : live.what ?? "Getting ready"}
        </p>
        <div className="mt-4 flex items-center gap-4">
          <div className="h-4 flex-1 overflow-hidden rounded-full bg-white/15" role="progressbar" aria-label="How much of this step is done" aria-valuemin={0} aria-valuemax={100} aria-valuenow={n?.done ?? 0}>
            <div className="h-full rounded-full bg-mint transition-[width] duration-700 motion-reduce:transition-none" style={{ width: `${n?.done ?? 0}%` }} />
          </div>
          <span className="display w-16 text-right text-[28px] tabular-nums">{n?.done ?? 0}%</span>
        </div>
        {n && (
          <>
            <p className="mt-3">{n.step ? `${n.step}, ` : ""}{left(n.left)}</p>
            <p className="mt-1 text-white/70">{live.what ? `Right now: ${live.what}` : n.why}</p>
          </>
        )}
      </div>
      <div className="min-w-0">
        <h3 className="text-[15px] text-white/70">Next</h3>
        <ol className="mt-2 space-y-2.5">
          {p.next.map((q, i) => (
            <li key={i} className="flex justify-between gap-4"><span className="min-w-0">{q.title}</span><span className="shrink-0 text-white/70">about {q.minutes} min</span></li>
          ))}
        </ol>
      </div>
    </div>
  );
}

/** How the exams came out, and the latest design next to the one it was compared with. */
function Exams({ t }: { t: Schooling }) {
  const L = t.marks.slice(-24);
  const said = { start: "First exam", again: "Exam again", new: "New rule", without: "Without a rule" };
  return (
    <div className="mt-8 border-t-2 border-line pt-6" data-testid="exams">
      <div className="grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.5fr)]">
        <div className="min-w-0">
          <h3 className="text-[19px] font-semibold">Exam marks</h3>
          {L.length ? (
            <>
              <p className="mt-1"><span className="display text-[44px]">{L[L.length - 1].mark.toFixed(1)}</span> out of 10{L.length > 1 && `, ${L[0].mark.toFixed(1)} at the start`}</p>
              <div className="mt-3 flex h-24 items-end gap-1" role="img" aria-label={`Exam marks so far: ${L.map((m) => m.mark.toFixed(1)).join(", ")}`}>
                {L.map((m, i) => <span key={i} className={`max-w-10 flex-1 rounded-t-md ${i === L.length - 1 ? "bg-mint" : "bg-ink/20"}`} style={{ height: `${Math.max(4, m.mark * 10)}%` }} />)}
              </div>
            </>
          ) : <p className="mt-2 text-soft">The first exam comes after a few practice rounds.</p>}
          <p className="mt-4">{t.rounds} rounds on {t.moments} moments from the videos you like. {t.of > 0 && `Its design was judged better in ${t.won} of the last ${t.of}.`}</p>
          {t.exams.length > 0 && (
            <ul className="mt-4 space-y-2">
              {t.exams.filter((e) => e.rule).slice(0, 4).map((e) => (
                <li key={e.at + e.rule} className="break-words"><b>{said[e.what]}, {e.kept ? "kept" : "dropped"}</b> ({e.was.toFixed(1)} to {e.mark.toFixed(1)}): {e.rule}</li>
              ))}
            </ul>
          )}
        </div>
        {t.last && (
          <div className="grid min-w-0 gap-5 sm:grid-cols-2">
            {([["ours", "Its own design", t.last.us], ["theirs", "From the video you like", t.last.them]] as const).map(([k, name, n]) => (
              <figure key={k} className="min-w-0">
                <img src={api.trainPicture(k, t.last!.at)} alt={`Six moments: ${name.toLowerCase()}`} className="w-full rounded-xl bg-ink" />
                <figcaption className="mt-2"><b>{name}</b>, {n.toFixed(1)} out of 10</figcaption>
              </figure>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function Learned({ title, L }: { title: string; L: string[] }) {
  return (
    <div className="min-w-0">
      <h3 className="text-[19px] font-semibold">{title}</h3>
      {L.length ? <ul className="mt-2 list-disc space-y-2 pl-5">{L.map((x) => <li key={x} className="break-words">{x}</li>)}</ul> : <p className="mt-2 text-soft">Nothing yet.</p>}
    </div>
  );
}

function Drop({ busy, onAdd, onChoose, label, dark = false, testid }: { busy: string | null; onAdd: (f: File[]) => void; onChoose: () => void; label: string; dark?: boolean; testid: string }) {
  const [over, setOver] = useState(false);
  return (
    <button
      type="button"
      data-testid={testid}
      disabled={!!busy}
      onClick={onChoose}
      onDragOver={(e) => (e.preventDefault(), setOver(true))}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        const f = [...e.dataTransfer.files];
        if (f.length && !busy) onAdd(f);
      }}
      className={`mt-5 flex w-full flex-col items-center justify-center rounded-[22px] px-5 py-8 text-center text-ink ${over ? "bg-mint" : dark ? "bg-white hover:bg-mint" : "bg-sun hover:bg-mint"}`}
    >
      <span className="display text-[26px]">{busy ?? (over ? "Let go" : label)}</span>
      {!busy && <span className="mt-1.5">or click to choose. Chosen files stay where they are, dropped files are copied.</span>}
    </button>
  );
}

function MyClips({ clips, busy, onAdd, onChoose, act }: { clips: ShelfItem[]; busy: string | null; onAdd: (f: File[]) => void; onChoose: () => void; act: (p: Promise<unknown>) => void }) {
  const talking = clips.filter((c) => c.kind !== "extra");
  const extra = clips.filter((c) => c.kind === "extra");
  const move = (id: string, by: number) => {
    const ids = talking.map((c) => c.id);
    const i = ids.indexOf(id);
    [ids[i], ids[i + by]] = [ids[i + by], ids[i]];
    act(api.directorOrder("clips", [...ids, ...extra.map((c) => c.id)]));
  };
  return (
    <section className="min-w-0 rounded-[28px] bg-white p-6 lg:p-8" aria-labelledby="clips-h">
      <h2 id="clips-h" className="display text-[34px]">My clips</h2>
      <p className="mt-2 max-w-[60ch] text-soft">Leave your mistakes and repeated takes in. If you say a line three times, it keeps the best one.</p>
      <Drop testid="clips-drop" busy={busy} onAdd={onAdd} onChoose={onChoose} label="Drop your clips here" />
      {clips.length > 0 && (
        <div className="mt-8 grid gap-8 xl:grid-cols-2">
          <div className="min-w-0">
            <h3 className="title">You talking{talking.length > 0 && <span className="font-normal text-soft"> {total(talking)}</span>}</h3>
            <p className="mt-1 text-soft">In the order you say it in the video.</p>
            <ol className="mt-3" data-testid="talking">
              {talking.map((c, i) => (
                <Row key={c.id} c={c} from="clips" act={act}>
                  <button type="button" className="-my-1 h-8 w-8 rounded-lg text-[18px] text-ink hover:bg-wash disabled:opacity-25" disabled={!i} aria-label={`Move ${c.name} earlier`} onClick={() => move(c.id, -1)}>↑</button>
                  <button type="button" className="-my-1 h-8 w-8 rounded-lg text-[18px] text-ink hover:bg-wash disabled:opacity-25" disabled={i === talking.length - 1} aria-label={`Move ${c.name} later`} onClick={() => move(c.id, 1)}>↓</button>
                  {c.kind && <button type="button" className="hover:underline" onClick={() => act(api.directorKind(c.id, "extra"))}>Not talking</button>}
                </Row>
              ))}
              {!talking.length && <li className="text-soft">None yet.</li>}
            </ol>
          </div>
          <div className="min-w-0">
            <h3 className="title">Extra clips{extra.length > 0 && <span className="font-normal text-soft"> {total(extra)}</span>}</h3>
            <p className="mt-1 text-soft">Shown over your voice where they fit what you say. Any order.</p>
            <ul className="mt-3" data-testid="extra">
              {extra.map((c) => (
                <Row key={c.id} c={c} from="clips" act={act}>
                  <button type="button" className="hover:underline" onClick={() => act(api.directorKind(c.id, "talking"))}>I talk in it</button>
                </Row>
              ))}
              {!extra.length && <li className="text-soft">None yet. Film your laptop, your hands typing, or an AI tool on screen.</li>}
            </ul>
          </div>
        </div>
      )}
    </section>
  );
}

function Row({ c, from, act, dark = false, children }: { c: ShelfItem; from: Shelf; act: (p: Promise<unknown>) => void; dark?: boolean; children?: React.ReactNode }) {
  const quiet = dark ? "text-white/70" : "text-soft";
  return (
    <li className={`flex items-center gap-4 border-t py-3 ${dark ? "border-white/15" : "border-line"}`} data-testid="shelf-item">
      <span className={`grid h-[54px] w-[96px] shrink-0 place-items-center overflow-hidden rounded-xl ${dark ? "bg-white/10" : "bg-wash"}`}>
        {c.ready && !c.problem && <img src={api.directorThumb(from, c.id)} alt="" className="h-full w-full object-cover" loading="lazy" />}
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate font-semibold" title={c.name}>{c.name.replace(/\.[^.]+$/, "")}</p>
        <p className={`text-[15px] ${c.missing || c.problem ? "text-now" : quiet}`}>
          {c.missing ? "The file was moved or deleted" : (c.problem ?? (c.ready ? `${time(c.seconds)}, ${c.shape ? SHAPE[c.shape] : ""}` : "Looking at it…"))}
        </p>
        {from === "creators" && c.ready && !c.problem && c.style !== null && <p className={`text-[15px] ${quiet}`}>{c.style ? style(c.style) : "Its style is measured next, while nothing else runs."}</p>}
        <div className={`flex flex-wrap items-center gap-x-3 text-[15px] ${quiet}`}>
          {children}
          <button type="button" className="hover:underline" aria-label={`Remove ${c.name}`}
            onClick={() => confirm(c.copied ? `Remove “${c.name}”? The copy in this app is deleted.` : `Remove “${c.name}” from the list? Your file stays where it is.`) && act(api.directorRemove(from, c.id))}>
            Remove
          </button>
        </div>
      </div>
    </li>
  );
}

function Creators({ d, busy, onAdd, onChoose, act }: { d: Director; busy: string | null; onAdd: (f: File[]) => void; onChoose: () => void; act: (p: Promise<unknown>) => void }) {
  const [text, setText] = useState("");
  const open = d.links.filter((l) => l.state !== "done");
  return (
    <section className="min-w-0 rounded-[28px] bg-ink p-6 text-white lg:p-8" aria-labelledby="creators-h">
      <h2 id="creators-h" className="display text-[34px]">Creators I like</h2>
      <p className="mt-2 text-white/75">Long videos whose editing you love. Only the style is learned. Their footage and music are never used.</p>
      <Drop testid="creators-drop" dark busy={busy} onAdd={onAdd} onChoose={onChoose} label="Drop videos here" />
      <form
        className="mt-3 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim()) act(api.directorLinks(text).then(() => setText("")));
        }}
      >
        <input aria-label="Links to videos" data-testid="creator-link" className="h-12 min-w-0 flex-1 rounded-xl bg-white/15 px-4 text-white placeholder:text-white/70 focus:bg-white focus:text-ink" placeholder="or paste a YouTube link" value={text} onChange={(e) => setText(e.target.value)} />
        <button type="submit" className="btn h-12" disabled={!text.trim()}>Add</button>
      </form>
      {open.map((l) => (
        <p key={l.url} className="mt-3 break-words text-[15px] text-white/75">
          {l.state === "failed" ? `${l.error ?? "Could not be downloaded."} ` : "Downloading "}
          {l.url.replace(/^https?:\/\/(www\.)?/, "").slice(0, 60)}
        </p>
      ))}
      <ul className="mt-5">
        {d.creators.map((c) => <Row key={c.id} c={c} from="creators" act={act} dark />)}
      </ul>
    </section>
  );
}

function MyBrand({ brand, onSaved, onError }: { brand: Brand; onSaved: (b: Brand) => void; onError: (e: ApiErrorBody | null) => void }) {
  const [f, setF] = useState(() => ({ ...brand, words: brand.words.join(", ") }));
  const [key, setKey] = useState("");
  const [saved, setSaved] = useState(false);
  const timer = useRef(0);
  const save = (p: Promise<Brand>) =>
    p
      .then((b) => {
        onSaved(b);
        onError(null);
        setSaved(true);
        window.clearTimeout(timer.current);
        timer.current = window.setTimeout(() => setSaved(false), 2500);
      })
      .catch((e) => onError(netError(e)));
  type Text = "name" | "handle" | "ending" | "words" | "music";
  const was = { ...brand, words: brand.words.join(", ") };
  const field = (k: Text, label: string, hint: string, placeholder = "") => (
    <label className="block">
      <span className="font-semibold">{label}</span>
      <input className="field mt-1.5" data-testid={`brand-${k}`} value={f[k]} placeholder={placeholder} onChange={(e) => setF({ ...f, [k]: e.target.value })} onBlur={() => f[k] !== was[k] && save(api.saveBrand({ [k]: f[k] }))} />
      <span className="mt-1 block text-[15px] text-soft">{hint}</span>
    </label>
  );
  const paper = f.mode === "dark" ? "#171b24" : "#eef0f5";
  const ink = f.mode === "dark" ? "#f4f6fa" : "#14161c";
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(f.accent.slice(i, i + 2), 16) || 0);
  const onAccent = 0.3 * r + 0.59 * g + 0.11 * b > 150 ? "#14161c" : "#ffffff";
  return (
    <section className="mt-6 rounded-[28px] bg-white p-6 lg:p-8" aria-labelledby="brand-h">
      <div className="flex items-baseline justify-between gap-4">
        <h2 id="brand-h" className="display text-[34px]">My brand</h2>
        <span role="status" className="font-semibold">{saved ? "Saved" : ""}</span>
      </div>
      <p className="mt-2 text-soft">Set this once. Every video uses it, and it saves by itself.</p>
      <div className="mt-6 grid grid-cols-[minmax(0,1fr)] gap-x-10 gap-y-7 lg:grid-cols-2">
        <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] content-start gap-6">
          <div className="grid grid-cols-[minmax(0,1fr)] gap-6 sm:grid-cols-2">
            {field("name", "Channel name", "Shown on the end screen.")}
            {field("handle", "Handle", "", "@yourname")}
          </div>
          <div className="grid grid-cols-[minmax(0,1fr)] gap-6 sm:grid-cols-2">
            <LogoBox which="light" brand={brand} save={save} label="Logo" hint="For light backgrounds." />
            <LogoBox which="dark" brand={brand} save={save} label="White logo" hint="For dark backgrounds, if you have one." />
          </div>
          {field("ending", "Last words on screen", "What the end screen asks people to do.", "Subscribe for more on AI")}
          {field("words", "Words to spell right", "Names and terms you say, with commas between them.", "ChatGPT, RAG, n8n")}
        </div>
        <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] content-start gap-6">
          <div className="grid aspect-video place-items-center rounded-[20px] p-8" style={{ background: paper, color: ink }} aria-label="Preview of your colour">
            <p className="display text-center text-[clamp(30px,3.6vw,54px)]">
              This is how your <span className="rounded-[.14em] px-[.14em]" style={{ background: f.accent, color: onAccent }}>colour</span> looks
            </p>
          </div>
          <div className="flex flex-wrap items-end gap-6">
            <label className="block">
              <span className="font-semibold">Colour</span>
              <input type="color" data-testid="brand-accent" className="mt-1.5 block h-12 w-24 cursor-pointer rounded-xl border-2 border-line bg-white p-1" value={f.accent} onChange={(e) => setF({ ...f, accent: e.target.value })} onBlur={() => f.accent !== brand.accent && save(api.saveBrand({ accent: f.accent }))} />
            </label>
            <fieldset>
              <legend className="font-semibold">Background of graphics</legend>
              <div className="mt-1.5 flex gap-2">
                {(["light", "dark"] as const).map((m) => (
                  <button key={m} type="button" aria-pressed={f.mode === m} className={`btn h-12 ${f.mode === m ? "border-ink bg-ink text-white hover:bg-ink" : "border-line"}`} onClick={() => (setF({ ...f, mode: m }), save(api.saveBrand({ mode: m })))}>
                    {m === "light" ? "Light" : "Dark"}
                  </button>
                ))}
              </div>
            </fieldset>
          </div>
          {field("music", "Music folder", "A folder with songs you are allowed to use.", "C:\\Users\\You\\Music\\For videos")}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              save(api.saveBrand({ stock_key: key }).then((x) => (setKey(""), x)));
            }}
          >
            <label className="block">
              <span className="font-semibold">Pexels key, for free stock clips</span>
              <span className="mt-1.5 flex gap-2">
                <input type="password" autoComplete="off" data-testid="brand-key" className="field" value={key} placeholder={brand.stock_key ? "Saved. Paste a new one to replace it" : "Paste your key"} onChange={(e) => setKey(e.target.value)} />
                <button type="submit" className="btn h-auto shrink-0" disabled={!key.trim()}>Save</button>
              </span>
            </label>
            <p className="mt-1 text-[15px] text-soft">
              Free from <a className="link" href="https://www.pexels.com/api/" target="_blank" rel="noreferrer">pexels.com/api</a>. It stays on this laptop.
            </p>
          </form>
        </div>
      </div>
    </section>
  );
}

function LogoBox({ which, brand, save, label, hint }: { which: "light" | "dark"; brand: Brand; save: (p: Promise<Brand>) => void; label: string; hint: string }) {
  const input = useRef<HTMLInputElement>(null);
  const v = brand.logos[which];
  const take = (file: File | undefined) => {
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    save(api.saveLogo(which, fd));
  };
  return (
    <div>
      <span className="font-semibold">{label}</span>
      <button type="button" data-testid={`logo-${which}`} onClick={() => input.current?.click()} onDragOver={(e) => e.preventDefault()} onDrop={(e) => (e.preventDefault(), take(e.dataTransfer.files[0]))}
        className={`mt-1.5 grid h-28 w-full place-items-center overflow-hidden rounded-xl border-2 border-dashed p-3 ${which === "dark" ? "border-ink bg-ink text-white" : "border-line bg-white hover:border-soft"}`}>
        {v ? <img src={api.logoUrl(which, v)} alt={`Your ${label.toLowerCase()}`} className="max-h-20 max-w-full object-contain" /> : "Drop or choose a picture"}
      </button>
      <input ref={input} type="file" accept="image/png,image/jpeg,image/webp" className="hidden" aria-label={`Choose ${label.toLowerCase()}`} onChange={(e) => (take(e.target.files?.[0]), (e.target.value = ""))} />
      <p className="mt-1 text-[15px] text-soft">
        {hint}
        {v > 0 && <> <button type="button" className="link" onClick={() => save(api.dropLogo(which))}>Remove</button></>}
      </p>
    </div>
  );
}
