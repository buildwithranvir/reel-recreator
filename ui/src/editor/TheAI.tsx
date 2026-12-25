import { useEffect, useState } from "react";
import { api, type Director, type Helpers, type Learning, type Schooling } from "../api";
import type { Act } from "./bits";
import Live from "./Live";

/** What goes on right now, who does what in a video, and how the designer gets better. */
export default function TheAI({ d, act }: { d: Director; act: Act }) {
  return (
    <>
      <Live />
      <Team d={d} />
      {d.learning && <Learned l={d.learning} act={act} />}
    </>
  );
}

/** The programs behind a video, by the job they do. Whether they are there is read from this computer. */
function Team({ d }: { d: Director }) {
  const [h, setH] = useState<Helpers | null>(null);
  useEffect(() => {
    let live = true;
    api.helpers().then((x) => live && setH(x)).catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);
  const films = d.videos.filter((v) => v.files.length);
  const rest = [
    ["Whisper", "OpenAI", "Listens to your clips and writes down every word with its exact time.", "whisper"],
    ["Qwen 3.5", "Alibaba", "Suggests ideas to Gemma. Gemma’s own idea is used when it is better.", "qwen"],
  ] as const;
  const there = (k: keyof Helpers) => (!h ? "Looking for it…" : h[k] ? `On your laptop, ${h[k]!.toFixed(1)} GB` : k === "qwen" ? "Not found. Videos are made without it" : "Not found. Videos cannot be made well without it");
  return (
    <section aria-labelledby="team-h" className="mb-6 grid gap-x-12 gap-y-8 rounded-[28px] bg-white p-6 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)] lg:p-8" data-testid="team">
      <div className="min-w-0">
        <h2 id="team-h" className="display text-[clamp(34px,4.4vw,60px)]">Gemma designs your videos</h2>
        <p className="mt-4 max-w-[58ch] text-[18px]">It reads what you say, invents each graphic for that sentence, looks at the result and repairs it. It also carries out what you ask for in the timeline.</p>
        <dl className="mt-6 grid grid-cols-2 gap-x-8 gap-y-4 sm:grid-cols-3">
          {([
            ["Full name", "Gemma 4, 12B"],
            ["Made by", "Google"],
            ["Where it runs", there("gemma")],
            ["Costs", "Nothing"],
            ["Your finished videos", String(films.length)],
            ["Graphics in them", String(films.reduce((n, v) => n + v.graphics, 0))],
          ] as const).map(([k, x]) => <div key={k}><dt className="text-soft">{k}</dt><dd className="font-semibold">{x}</dd></div>)}
        </dl>
      </div>
      <div className="min-w-0 lg:border-l-2 lg:border-line lg:pl-10">
        <h3 className="title">Who helps</h3>
        <ul className="mt-4 space-y-5">
          {rest.map(([name, by, does, k]) => (
            <li key={k}><b className="font-semibold">{name}</b> <span className="text-soft">by {by}</span><p>{does}</p><p className="text-soft">{there(k)}</p></li>
          ))}
          <li><b className="font-semibold">The app itself</b><p>Cuts the clips, draws the graphics, sets the subtitles, makes the beat and checks the result.</p></li>
        </ul>
        <p className="mt-6 border-t-2 border-line pt-4">None of your clips or words leave this laptop.</p>
      </div>
    </section>
  );
}

/** The tool studies and practises on its own while the computer is free. */
function Learned({ l, act }: { l: Learning; act: Act }) {
  const rules = [...(l.train?.rules ?? []), ...l.notes.tall_full, ...l.notes.tall_beside, ...l.notes.full, ...l.notes.beside];
  const state = !l.on ? "Practice is off." : l.waiting ? "Waiting until your video is done." : l.working ? (l.now.what ?? "Starting…") : "Starting…";
  const p = l.train?.progress;
  return (
    <section aria-labelledby="practice-h" data-testid="practice">
      <div className="on-ink rounded-[28px] bg-ink p-6 text-white lg:p-8">
        <div className="flex flex-wrap items-start justify-between gap-x-10 gap-y-5">
          <div className="min-w-0 max-w-[64ch]">
            <h2 id="practice-h" className="display text-[clamp(26px,2.8vw,38px)]">How it gets better</h2>
            <p className="mt-3 text-white/75">It practises on the videos you like while your laptop is free: it designs their moments itself, compares, and keeps only what makes its next designs better. It also learns from every video it makes and from everything you change. When you start a video, practice stops at once.</p>
          </div>
          <button type="button" onClick={() => act(api.learning(!l.on))} aria-pressed={l.on} className={l.on ? "btn press h-12 hover:bg-white/15" : "go press"}>
            {l.on ? "Stop practising" : "Start practising"}
          </button>
        </div>
        {p ? <Running p={p} on={l.on} waiting={l.waiting} live={l.working ? l.now : {}} />
          : <p className="mt-6 border-t border-white/15 pt-5 text-[18px]" role="status"><b className="font-semibold">{state}</b>{l.on && l.working && l.now.about ? ` ${l.now.about}` : ""}</p>}
      </div>
      <div className="mt-6 rounded-[28px] bg-white p-6 lg:p-8">
        <dl className="grid grid-cols-2 gap-x-8 gap-y-5 sm:grid-cols-4">
          {([["Practice designs", l.practised + (l.train?.rounds ?? 0)], ["Good ones kept as examples", l.good], ["Reels studied", l.reels], ["Creators studied", l.studied]] as const).map(([k, n]) => (
            <div key={k} className="flex flex-col-reverse justify-end"><dt className="text-soft">{k}</dt><dd className="display text-[34px] tabular-nums">{n}</dd></div>
          ))}
        </dl>
        {l.before !== null && l.after !== null && <p className="mt-5">Mistakes in a first try: {l.before} at the beginning, {l.after} now.</p>}
        <details className="fold mt-6 border-t-2 border-line pt-5" data-testid="learned-more">
          <summary className="text-[18px]">Its exams and what it has learned</summary>
        {l.train && l.train.rounds > 0 && <Exams t={l.train} />}
        {(rules.length > 0 || l.mistakes.length > 0 || l.wishes.length > 0) && (
          <div className="mt-8 grid gap-x-10 gap-y-8 border-t-2 border-line pt-6 lg:grid-cols-3">
            <Notes title="Rules it follows" L={rules} />
            <Notes title="From its own mistakes" L={l.mistakes.map((m) => m.do)} />
            <Notes title="From you" L={l.wishes} />
          </div>
        )}
        </details>
      </div>
    </section>
  );
}

/** What it trains right now, how far it is, and what follows. */
function Running({ p, on, waiting, live }: { p: NonNullable<Schooling["progress"]>; on: boolean; waiting: boolean; live: Learning["now"] }) {
  const n = on && !waiting ? p.now : null;
  const left = (s: number) => (s < 60 ? "less than a minute left" : `about ${Math.round(s / 60)} min left`);
  return (
    <div className="mt-7 grid gap-x-10 gap-y-6 border-t border-white/15 pt-6 lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]" data-testid="running">
      <div className="min-w-0">
        <h3 className="text-white/75">Practising now</h3>
        <p className="mt-1 break-words text-[21px] font-semibold leading-snug" role="status">
          {n ? n.title : !on ? "Nothing, practice is off" : waiting ? "Waiting until your video is done" : live.what ?? "Getting ready"}
        </p>
        {n && <div className="mt-4 flex items-center gap-4">
          <div className="h-4 flex-1 overflow-hidden rounded-full bg-white/15" role="progressbar" aria-label="How much of this step is done" aria-valuemin={0} aria-valuemax={100} aria-valuenow={n.done}>
            <div className="h-full w-full origin-left bg-mint transition-transform duration-700 ease-(--ease-out-strong)" style={{ transform: `scaleX(${n.done / 100})` }} />
          </div>
          <span className="display w-16 text-right text-[28px] tabular-nums">{n.done}%</span>
        </div>}
        {n && (
          <>
            <p className="mt-3">{n.step ? `${n.step}, ` : ""}{left(n.left)}</p>
            <p className="mt-1 text-white/75">{live.what ? `Right now: ${live.what}` : n.why}</p>
          </>
        )}
      </div>
      <div className="min-w-0">
        <h3 className="text-white/75">Next</h3>
        <ol className="mt-2 space-y-2.5">
          {p.next.map((q, i) => (
            <li key={i} className="flex justify-between gap-4"><span className="min-w-0">{q.title}</span><span className="shrink-0 text-white/75">about {q.minutes} min</span></li>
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
          <h3 className="title">Exam marks</h3>
          {L.length ? (
            <>
              <p className="mt-1"><span className="display text-[44px]">{L[L.length - 1].mark.toFixed(1)}</span> out of 10{L.length > 1 && `, ${L[0].mark.toFixed(1)} at the start`}</p>
              <div className="mt-3 flex h-24 items-end gap-1" role="img" aria-label={`Exam marks so far: ${L.map((m) => m.mark.toFixed(1)).join(", ")}`}>
                {L.map((m, i) => <span key={i} className={`max-w-10 flex-1 rounded-t-md ${i === L.length - 1 ? "bg-mint" : "bg-ink/20"}`} style={{ height: `${Math.max(4, m.mark * 10)}%` }} />)}
              </div>
            </>
          ) : <p className="mt-2 text-soft">The first exam comes after a few practice rounds.</p>}
          <p className="mt-4">{t.rounds} rounds on {t.moments} moments from the videos you like. {t.of > 0 && `Its design was judged better in ${t.won} of the last ${t.of}.`}</p>
        </div>
        <div className="min-w-0">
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
        {t.exams.length > 0 && (
            <ul className="mt-6 space-y-2">
            {t.exams.filter((e) => e.rule).slice(0, 4).map((e) => (
                <li key={e.at + e.rule} className="break-words"><b>{said[e.what]}, {e.kept ? "kept" : "dropped"}</b> ({e.was.toFixed(1)} to {e.mark.toFixed(1)}): {e.rule}</li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}

function Notes({ title, L }: { title: string; L: string[] }) {
  return (
    <div className="min-w-0">
      <h3 className="title">{title}</h3>
      {L.length ? (
        <>
          <ul className="mt-3 list-disc space-y-2 pl-5">{L.slice(0, 6).map((x) => <li key={x} className="break-words">{x}</li>)}</ul>
          {L.length > 6 && (
            <details className="fold mt-3">
              <summary>{L.length - 6} more</summary>
              <ul className="list-disc space-y-2 pl-5 pt-2">{L.slice(6).map((x) => <li key={x} className="break-words">{x}</li>)}</ul>
            </details>
          )}
        </>
      ) : <p className="mt-2 text-soft">Nothing yet.</p>}
    </div>
  );
}
