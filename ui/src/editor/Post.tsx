import { useState } from "react";
import { api, type MadeVideo, type PostKind } from "../api";
import { Switch, type Act } from "./bits";
import Tags from "./Tags";

type Kind = PostKind | "tags";
const KINDS: readonly (readonly [Kind, string])[] = [["captions", "Captions"], ["titles", "Titles"], ["descriptions", "Descriptions"], ["tags", "Tags"]];

/** Ten of each to choose from, written from what is said in the video. */
export default function Post({ v, act, busy }: { v: MadeVideo; act: Act; busy: boolean }) {
  const [kind, setKind] = useState<Kind>("captions");
  const [copied, setCopied] = useState("");
  const [writing, setWriting] = useState(false);
  const L = v.post?.[kind] ?? [];
  const any = KINDS.some(([k]) => v.post?.[k]?.length);
  const copy = (t: string) => navigator.clipboard.writeText(t).then(() => {
    setCopied(t);
    window.setTimeout(() => setCopied((c) => (c === t ? "" : c)), 1800);
  });
  const write = () => {
    setWriting(true);
    act(api.videoTexts(v.id).finally(() => setWriting(false)));
  };
  return (
    <section className="mt-3 rounded-[20px] bg-raised p-5 lg:p-6" aria-labelledby="post-h" data-testid="post">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
        <h3 id="post-h" className="title">Ready to post</h3>
        {(kind !== "tags" || !any) && <button type="button" className="btn press hover:bg-white/15" disabled={busy || writing} onClick={write}>{writing ? "Writing, about four minutes…" : any ? "Write new ones" : "Write them"}</button>}
      </div>
      {any ? (
        <>
          <div className="mt-4"><Switch label="What to write" all={KINDS} on={kind} pick={setKind} /></div>
          {kind === "tags" ? <Tags v={v} act={act} busy={busy} /> : <>
          <p className="mt-4 text-white/75">{kind === "captions" ? "For Instagram" : "For YouTube"}</p>
          <ol className="mt-1 divide-y divide-white/12">
            {L.map((t) => (
              <li key={t} className="flex items-start justify-between gap-4 py-3">
                <p className="min-w-0 max-w-[75ch] whitespace-pre-line [overflow-wrap:anywhere]">{t}</p>
                <button type="button" className="btn press min-w-[88px] shrink-0 hover:bg-white/15" aria-label={`Copy: ${t.split("\n")[0]}`} onClick={() => copy(t)}>{copied === t ? "Copied" : "Copy"}</button>
              </li>
            ))}
          </ol>
          {!L.length && <p className="mt-4 text-white/75">None of these could be used. Press Write new ones.</p>}
          <p className="sr-only" role="status">{copied ? "Copied" : ""}</p>
          </>}
        </>
      ) : <p className="mt-2 max-w-[60ch] text-white/75">10 captions, 10 YouTube titles, 10 YouTube descriptions and a set of tags, written from what you say in this video.</p>}
    </section>
  );
}
