import { useRef, useState } from "react";
import {
  api,
  DEFAULT_ENGINE,
  engineUrl,
  netError,
  REPO_URL,
  setEngineUrl,
  type ApiErrorBody,
  type Job,
} from "./api";
import { go } from "./App";
import Problem from "./components/Problem";
import Shell from "./components/Shell";

const isVideo = (f: File) =>
  f.type.startsWith("video/") || /\.(mp4|mov|m4v|mkv|webm|avi)$/i.test(f.name);
const STEPS = [
  "Drop a reel",
  "It gets separated",
  "Put your clips on its timeline",
  "Get your edit, and tell it what to change",
];

const stateOf = (j: Job) => {
  if (j.kind !== "remake") return "Not edited yet";
  if (j.status === "running" || j.status === "queued")
    return j.phase === "study" ? "Being separated…" : "Being edited…";
  if (j.status === "failed") return "Stopped by a problem";
  if (j.status === "cancelled") return "Stopped";
  return j.phase === "study" ? "Waiting for clips" : "Edited";
};

/** Step one: drop the reel. */
export default function Start({
  up,
  jobs,
  onJobs,
}: {
  up: boolean;
  jobs: Job[];
  onJobs: () => void;
}) {
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const input = useRef<HTMLInputElement>(null);

  async function take(f: File | undefined) {
    if (!f || busy) return;
    if (!isVideo(f))
      return setErr({
        code: "",
        message: `${f.name} is not a video.`,
        fix: "Choose an .mp4 or .mov file.",
      });
    setErr(null);
    setBusy(true);
    const fd = new FormData();
    fd.append("file", f);
    fd.append("name", f.name.replace(/\.[^.]+$/, ""));
    try {
      go(`/project/${(await api.remake(fd)).id}`);
    } catch (e) {
      setErr(netError(e));
      setBusy(false);
    }
  }
  const [link, setLink] = useState("");
  async function fromLink() {
    if (busy || !link.trim()) return;
    setErr(null);
    setBusy(true);
    const fd = new FormData();
    fd.append("url", link.trim());
    try {
      go(`/project/${(await api.remake(fd)).id}`);
    } catch (e) {
      setErr(netError(e));
      setBusy(false);
    }
  }
  // a reel that was only taken apart before becomes one that can be edited
  const open = (j: Job) =>
    (j.kind === "remake" ? Promise.resolve({ id: j.id }) : api.adopt(j.id))
      .then((x) => go(`/project/${x.id}`))
      .catch((e) => setErr(netError(e)));

  async function remove(j: Job) {
    if (!confirm(`Delete “${j.title || "this project"}” and its files?`))
      return;
    try {
      await api.remove(j.id);
      onJobs();
    } catch (e) {
      setErr(netError(e));
    }
  }

  if (!up)
    return (
      <div className="room grid min-h-full content-center justify-items-center gap-8 px-5 py-12">
        <p className="display text-[25px]" translate="no">REEL RECREATOR</p>
        <Offline />
      </div>
    );
  return (
    <Shell
      at="recreate"
      title="Recreate a reel"
      about="You put your clips on the shots you want. The other shots, text, cuts and sound come along. For graphics and screen recordings, take the Editor."
      onDragOver={(e) => (e.preventDefault(), setDrag(true))}
      onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget as Node) && setDrag(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDrag(false);
        take(e.dataTransfer.files?.[0]);
      }}
    >
      <Problem error={err} onClose={() => setErr(null)} className="mb-4 rounded-xl" />
      <section className="on-ink grid grid-cols-1 items-center gap-x-10 gap-y-7 rounded-[26px] bg-ink p-5 text-white lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)] lg:p-8">
        <ol className="space-y-3 text-[18px] lg:pl-4">
          {STEPS.map((s, i) => (
            <li key={s} className="flex items-center gap-3">
              <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-full text-[15px] font-semibold tabular-nums ${i ? "bg-white/15" : "bg-mint text-ink"}`}>{i + 1}</span>
              {s}
            </li>
          ))}
        </ol>
        <div>
          <button type="button" data-testid="reel-drop" disabled={busy} onClick={() => input.current?.click()}
            className={`press flex min-h-[min(44vh,360px)] w-full flex-col items-center justify-center rounded-[20px] px-6 text-center text-ink ${drag ? "bg-white" : "bg-sun hover:bg-white"}`}>
            <span className="display text-[clamp(28px,3.2vw,44px)]">{busy ? "Adding it…" : drag ? "Let go" : "Drop your reel here"}</span>
            <span className="mt-2">{busy ? "One moment" : "or click to choose a video"}</span>
          </button>
          <form className="mt-3 flex gap-2" onSubmit={(e) => (e.preventDefault(), fromLink())}>
            <input data-testid="reel-link" aria-label="Link to a reel" spellCheck={false} placeholder="Or paste a link to a reel" value={link} onChange={(e) => setLink(e.target.value)}
              className="h-12 min-w-0 flex-1 rounded-xl bg-white/15 px-4 text-white placeholder:text-white/70 focus:bg-white focus:text-ink" />
            <button type="submit" className="go press" disabled={busy || !link.trim()}>{busy && link ? "Getting it…" : "Go"}</button>
          </form>
        </div>
        <input ref={input} data-testid="reel-input" type="file" accept="video/*" className="hidden" aria-label="Choose a reel" onChange={(e) => take(e.target.files?.[0])} />
      </section>
      {jobs.length > 0 && (
        <section className="mt-9">
          <h2 className="display text-[26px]">Your recreated reels</h2>
          <ul className="mt-5 grid grid-cols-2 gap-x-5 gap-y-7 md:grid-cols-3 xl:grid-cols-5">
            {jobs.map((j) => (
              <li key={j.id} data-testid="project" className="min-w-0">
                <button
                  type="button"
                  className="group block w-full text-left"
                  onClick={() => open(j)}
                >
                  <span className="block aspect-video overflow-hidden rounded-2xl bg-ink">
                    {j.has_thumb && (
                      <img
                        src={`${api.fileUrl(j.id, "thumb")}?v=${j.finished ?? 0}`}
                        alt=""
                        width={320}
                        height={180}
                        loading="lazy"
                        className="h-full w-full object-cover group-hover:opacity-85"
                      />
                    )}
                  </span>
                  <span className="mt-2 block truncate font-semibold">
                    {j.title || "Reel"}
                  </span>
                </button>
                <div className="flex justify-between gap-3 text-[15px] text-soft">
                  <span className="truncate">{stateOf(j)}</span>
                  {j.status !== "running" && (
                    <button
                      type="button"
                      className="hover:text-now"
                      aria-label={`Delete ${j.title || "project"}`}
                      onClick={() => remove(j)}
                    >
                      Delete
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </Shell>
  );
}

/** The web page, when Reel Recreator is not running on this computer. */
function Offline() {
  const [url, setUrl] = useState(engineUrl() || DEFAULT_ENGINE);
  return (
    <div data-testid="connect" className="w-full max-w-[560px] rounded-[26px] bg-white p-8 text-ink">
      <h2 className="display text-[34px]">First, open it on your computer</h2>
      <p className="mt-4 text-[17px]">
        Double-click the Reel Recreator icon on your desktop. This page connects
        by itself.
      </p>
      <p className="mt-3 text-soft">
        If your browser asks to access your local network, choose Allow.
      </p>
      {REPO_URL && (
        <p className="mt-3">
          Don’t have it yet?{" "}
          <a className="link" href={REPO_URL} target="_blank" rel="noreferrer">
            Install it
          </a>
        </p>
      )}
      <details className="mt-5 text-[15px] text-soft">
        <summary>Trouble connecting?</summary>
        <p className="mt-2">
          Use Chrome, Edge or Firefox. If you changed its address, enter it
          here.
        </p>
        <div className="mt-2 flex gap-2">
          <input
            aria-label="Address"
            data-testid="engine-url"
            spellCheck={false}
            className="field"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
          <button
            type="button"
            className="btn h-auto"
            onClick={() => setEngineUrl(url)}
          >
            Save
          </button>
        </div>
      </details>
    </div>
  );
}
