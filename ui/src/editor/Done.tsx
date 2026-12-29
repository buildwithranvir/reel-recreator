import { useEffect, useRef, useState } from "react";
import { api, type Goes, type MadeVideo } from "../api";
import type { Act } from "./bits";

type Answer = { save: boolean; capcut: boolean; originals: boolean };

const room = (n: number) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(n / 1e6))} MB`);

/** Ends a project: its files go, what was learned stays. */
export default function Done({ v, act, busy, letGo, back, tell }: { v: MadeVideo; act: Act; busy: boolean; letGo: () => void; back: () => void; tell: (t: string) => void }) {
  const [goes, setGoes] = useState<Goes | null>(null);
  const ask = () => act(api.videoGoes(v.id).then(setGoes));
  function go(y: Answer) {
    letGo();
    setGoes(null);
    act(api.videoDone(v.id, y).then(
      (r) => tell(`“${v.name}” is done. ${r.freed ? `${room(r.freed)} are free again, and what` : "What"} the tool learned from it stays.${r.left ? ` ${r.left === 1 ? "One file" : `${r.left} files`} could not go to the recycle bin and stayed where ${r.left === 1 ? "it was" : "they were"}.` : ""}`),
      (e) => { back(); throw e; },
    ));
  }
  return (
    <>
      <button type="button" className="btn press h-12 hover:bg-white/15" disabled={busy} onClick={ask} data-testid="project-done">This project is done</button>
      {goes && <Ask v={v} x={goes} close={() => setGoes(null)} go={go} />}
    </>
  );
}

function Ask({ v, x, close, go }: { v: MadeVideo; x: Goes; close: () => void; go: (y: Answer) => void }) {
  const box = useRef<HTMLDialogElement>(null);
  const [save, setSave] = useState(x.finished && !x.saved);
  const [capcut, setCapcut] = useState(true);
  const [originals, setOriginals] = useState(true);
  useEffect(() => box.current?.showModal(), []);
  const free = x.bytes + (capcut ? x.capcut_bytes : 0);
  const tick = (on: boolean, set: (on: boolean) => void, name: string, text: string) => (
    <label className="flex cursor-pointer items-start gap-3 rounded-xl border-2 border-line p-3 hover:border-soft">
      <input type="checkbox" className="mt-1 h-5 w-5 shrink-0" checked={on} onChange={(e) => set(e.target.checked)} />
      <span className="min-w-0 [overflow-wrap:anywhere]"><b className="block">{name}</b><span className="text-soft">{text}</span></span>
    </label>
  );
  return (
    <dialog ref={box} onClose={close} aria-labelledby="done-h" data-testid="done-ask" className="m-auto max-h-[88vh] w-[min(560px,calc(100vw-32px))] overscroll-contain rounded-3xl bg-white p-6 text-ink backdrop:bg-black/60">
      <h2 id="done-h" className="title [overflow-wrap:anywhere]">Is “{v.name}” done?</h2>
      <p className="mt-3">{x.versions > 1 ? x.versions === 2 ? "Both versions" : `All ${x.versions} versions` : "The video"}, the working files and the posting texts are deleted{x.clips ? `, and ${x.clips === 1 ? "its clip leaves" : `its ${x.clips} clips leave`} the list` : ""}. This cannot be undone.</p>
      <p className="mt-2 font-semibold">What the tool learned from it stays.</p>
      <div className="mt-4 grid gap-2">
        {x.finished && (x.saved ? <p className="text-soft">The finished reel is on your desktop in “Finished Reel” and stays there.</p> : tick(save, setSave, "Save the finished reel first", "On your desktop, in the folder “Finished Reel”. Without this it is gone."))}
        {x.capcut_bytes > 0 && tick(capcut, setCapcut, `Delete it from CapCut too (${room(x.capcut_bytes)})`, [x.drafts.length ? `The project ${x.drafts.map((n) => `“${n}”`).join(", ")}.` : "", x.exports.length ? `From your folder “CapCut Projects”: ${x.exports.join(", ")}.` : "", "Close CapCut first."].filter(Boolean).join(" "))}
        {x.originals > 0 && tick(originals, setOriginals, `Move ${x.originals === 1 ? "the video" : `the ${x.originals} videos`} it was made from to the recycle bin (${room(x.original_bytes)})`, `Your recordings and the sample reel, from ${x.folders.join(" and ")}. The room is free once you empty the bin.`)}
      </div>
      <div className="mt-6 flex flex-wrap items-center justify-end gap-3">
        <button type="button" className="btn h-12" autoFocus onClick={() => box.current?.close()}>Not yet</button>
        <button type="button" className="btn-main press !h-12" onClick={() => go({ save, capcut, originals })} data-testid="done-go">Done, free {room(free)}</button>
      </div>
    </dialog>
  );
}
