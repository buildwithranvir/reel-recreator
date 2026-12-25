import { useEffect, useState } from "react";
import { api, type Director, type Helpers, type Learning, type Schooling } from "../api";
import { plain, type Act } from "./bits";
import Live from "./Live";
import Loops from "./Loops";

/** What goes on right now, and below it what it has learned. */
export default function TheAI({ d, act }: { d: Director; act: Act }) {
  return (
    <>
      <Live on={!!d.learning?.on} act={act} />
      <div className="rounded-[26px] bg-white p-5 lg:p-7">
        {d.learning && <Learned l={d.learning} d={d} act={act} />}
        <Team />
        <p className="border-t-2 border-line pt-5">For reels in which nobody talks there is a second, smaller training: <a className="link" href="#/train">the reel copier</a>.</p>
      </div>
    </>
  );
}

/** The programs behind a video, by the job they do. Whether they are there is read from this computer. */
function Team() {
  const [h, setH] = useState<Helpers | null>(null);
  useEffect(() => {
    let live = true;
    api.helpers().then((x) => live && setH(x)).catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);
  const rest = [
    ["Whisper", "OpenAI", "Listens to your clips and writes down every word with its exact time.", "whisper"],
    ["Qwen 3.5", "Alibaba", "Suggests ideas to Gemma. Gemma’s own idea is used when it is better.", "qwen"],
  ] as const;
  const there = (k: keyof Helpers) => (!h ? "Looking for it…" : h[k] ? `On your laptop, ${h[k]!.toFixed(1)} GB` : k === "qwen" ? "Not found. Videos are made without it" : "Not found. Videos cannot be made well without it");
  const all = [["Gemma 4, 12B", "Google", "Reads what you say, invents each graphic for that sentence, looks at the result and repairs it. It also carries out what you ask for in the timeline.", "gemma"], ...rest] as const;
  return (
    <Fold title="Who does what">
      <dl className="grid gap-x-12 gap-y-6 lg:grid-cols-2" data-testid="team">
        {all.map(([name, by, does, k]) => <div key={k}><dt><b className="font-semibold">{name}</b> <span className="text-soft">by {by}</span></dt><dd>{does} <span className="text-soft">{there(k)}.</span></dd></div>)}
        <div><dt className="font-semibold">The app itself</dt><dd>Cuts the clips, draws the graphics, sets the subtitles, makes the beat and checks the result.</dd></div>
      </dl>
    </Fold>
  );
}

/** One line that opens. Everything that is only sometimes interesting stands behind one. */
function Fold({ title, n, children }: { title: string; n?: number; children: React.ReactNode }) {
  return (
    <details className="fold border-t-2 border-line">
      <summary className="py-4 text-[18px]">{title}{n !== undefined && <span className="ml-2 font-normal tabular-nums text-soft">{n}</span>}</summary>
      <div className="pb-7 pt-2">{children}</div>
    </details>
  );
}

/** Gemma studies and trains on its own while the computer is free. */
function Learned({ l, d, act }: { l: Learning; d: Director; act: Act }) {
  const rules = [...(l.train?.rules ?? []), ...l.notes.tall_full, ...l.notes.tall_beside, ...l.notes.full, ...l.notes.beside];
  const next = l.on ? (l.train?.progress?.next ?? []) : [];
  return (
    <section aria-labelledby="practice-h" data-testid="practice">
      <h2 id="practice-h" className="display text-[26px]">What Gemma trains on</h2>
      <p className="mt-2 max-w-[68ch] text-soft">Gemma studies the reels and YouTube videos you add, then designs moments from them itself, without looking, and compares. What helps is saved as rules and examples that it uses in your videos.</p>
      <div className="mt-6 grid gap-x-12 gap-y-6 lg:grid-cols-2" data-testid="sources">
        <Sources name="Reels" L={d.reels} none="None yet. Paste some under Learns from." />
        <Sources name="YouTube videos" L={d.creators} none="None yet. Paste some under Learns from." />
      </div>
      {d.creators.length + d.reels.length > 0 && <div className="mt-8">
        <h3 className="title">Training loops</h3>
        <p className="mb-3 mt-1 max-w-[68ch] text-soft">One loop: Gemma designs every moment of a video once and compares. It stops by itself after two loops with a decent mark, or after three. Marks go from 0 to 10.</p>
        <Loops of="videos" act={act} go={api.learnAgain} busy={l.on ? (l.finished ? "Everything has had its loops. Nothing is running." : undefined) : "Training is switched off. This switches it on."}
          L={[...d.reels, ...d.creators].map((c) => ({ id: c.id, name: c.title || plain(c.name), loops: c.training?.loops ?? 0, want: c.training?.want, finished: !!c.training?.finished, mark: c.training?.mark ?? null, begun: c.training?.begun }))} />
      </div>}
      <dl className="mb-7 mt-8 grid grid-cols-2 gap-x-8 gap-y-5 sm:grid-cols-4">
        {([["Reels studied", l.reels], ["YouTube videos studied", l.studied], ["Training designs", l.practised + (l.train?.rounds ?? 0)], ["Kept as good examples", l.good]] as const).map(([k, n]) => (
          <div key={k} className="flex flex-col-reverse justify-end"><dt className="text-soft">{k}</dt><dd className="display text-[34px] tabular-nums">{n}</dd></div>
        ))}
      </dl>
      {next.length > 0 && <Fold title="What it does next">
        <ol className="max-w-[60ch] space-y-2">{next.map((q, i) => <li key={i} className="flex justify-between gap-4"><span className="min-w-0">{q.title}</span><span className="shrink-0 text-soft">about {q.minutes} min</span></li>)}</ol>
      </Fold>}
      {l.train && l.train.rounds > 0 && <Fold title="Its exam marks"><Exams t={l.train} /></Fold>}
      {([["Rules it follows", rules], ["Learned from its own mistakes", l.mistakes.map((m) => m.do)], ["Learned from you", l.wishes]] as const).map(([k, L]) => L.length > 0 && (
        <Fold key={k} title={k} n={L.length}><ul className="max-w-[80ch] list-disc space-y-2 pl-5">{L.map((x) => <li key={x} className="break-words">{x}</li>)}</ul></Fold>
      ))}
    </section>
  );
}

/** The videos it learns from, by name. */
function Sources({ name, L, none }: { name: string; L: Director["reels"]; none: string }) {
  return (
    <div className="min-w-0">
      <h3 className="title">{name} <span className="font-normal tabular-nums text-soft">{L.length}</span></h3>
      {L.length ? <ul className="mt-2 space-y-1">{L.map((c) => <li key={c.id} className="truncate" title={c.title || plain(c.name)}>{c.title || plain(c.name)}{!c.learned && <span className="text-soft">, not studied yet</span>}</li>)}</ul> : <p className="mt-2 text-soft">{none}</p>}
    </div>
  );
}

/** How the exams came out, and the latest design next to the one it was compared with. */
function Exams({ t }: { t: Schooling }) {
  const L = t.marks.slice(-24);
  const said = { start: "First exam", again: "Exam again", new: "New rule", without: "Without a rule" };
  return (
    <div data-testid="exams">
      <div className="grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.5fr)]">
        <div className="min-w-0">
          {L.length ? (
            <>
              <p className="mt-1"><span className="display text-[44px]">{L[L.length - 1].mark.toFixed(1)}</span> out of 10{L.length > 1 && `, ${L[0].mark.toFixed(1)} at the start`}</p>
              <div className="mt-3 flex h-24 items-end gap-1" role="img" aria-label={`Exam marks so far: ${L.map((m) => m.mark.toFixed(1)).join(", ")}`}>
                {L.map((m, i) => <span key={i} className={`max-w-10 flex-1 rounded-t-md ${i === L.length - 1 ? "bg-mint" : "bg-ink/20"}`} style={{ height: `${Math.max(4, m.mark * 10)}%` }} />)}
              </div>
            </>
          ) : <p className="mt-2 text-soft">The first exam comes after a few training rounds.</p>}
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
