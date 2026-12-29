import { useState } from "react";
import { api, type MadeVideo } from "../api";
import type { Act } from "./bits";

const ROOM = 500;
/** As YouTube counts: the commas too, and quotation marks around every tag with a space. */
const length = (L: string[]) => L.reduce((n, t) => n + t.length + (t.includes(" ") ? 2 : 0), 0) + Math.max(0, L.length - 1);

/** One set of tags, copied as a whole for the tags box of YouTube. */
export default function Tags({ v, act, busy }: { v: MadeVideo; act: Act; busy: boolean }) {
  const all = v.post?.tags ?? [];
  const set = all.join();
  const [out, setOut] = useState<{ of: string; tags: string[] }>({ of: "", tags: [] }); // taken out of this set by hand
  const [title, setTitle] = useState("");
  const [making, setMaking] = useState(false);
  const [copied, setCopied] = useState(false);
  const gone = out.of === set ? out.tags : [];
  const L = all.filter((t) => !gone.includes(t));
  const copy = () => navigator.clipboard.writeText(L.join(",")).then(() => {
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  });
  const make = () => {
    setMaking(true);
    act(api.videoTags(v.id, title).finally(() => setMaking(false)));
  };
  return (
    <div data-testid="tags">
      {all.length > 0 && (
        <>
          <div className="mt-4 flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
            <p className="text-white/75">{L.length} tags, {length(L)} of {ROOM} characters. Press a tag to take it out.</p>
            <button type="button" className="go press" disabled={!L.length} onClick={copy} data-testid="copy-tags">{copied ? "Copied" : "Copy all tags"}</button>
          </div>
          <ul className="mt-4 flex flex-wrap gap-2">
            {L.map((t) => (
              <li key={t} className="max-w-full">
                <button type="button" className="press min-h-10 max-w-full rounded-full bg-white/10 px-4 py-2 text-left [overflow-wrap:anywhere] hover:bg-white/20" aria-label={`Take out: ${t}`} onClick={() => setOut({ of: set, tags: [...gone, t] })}>{t}</button>
              </li>
            ))}
          </ul>
          {gone.length > 0 && <button type="button" className="quiet mt-3 text-white/75 hover:text-white" onClick={() => setOut({ of: "", tags: [] })}>Put {gone.length === 1 ? "it" : `all ${gone.length}`} back</button>}
          <p className="mt-4 max-w-[62ch] text-white/75">In YouTube Studio open Show more, click into the Tags box and paste. All of them go in at once.</p>
        </>
      )}
      <form className="mt-5 flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); make(); }}>
        <label className="min-w-0 flex-1 basis-[280px]">
          <span className="text-white/75">Your title or caption, if the tags should fit it (optional)</span>
          <input className="mt-1.5 h-12 w-full rounded-xl border border-white/25 bg-transparent px-4 text-white" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} name="tag-title" autoComplete="off" />
        </label>
        <button type="submit" className="btn press h-12 hover:bg-white/15" disabled={busy || making} data-testid="new-tags">{making ? "Making tags\u2026" : all.length ? "Make new tags" : "Make tags"}</button>
      </form>
      <p className="sr-only" role="status">{copied ? "Copied" : making ? "Making tags" : ""}</p>
    </div>
  );
}
