import { useEffect, useRef, useState } from "react";
import { api, DEFAULT_ENGINE, engineUrl, netError, REPO_URL, setEngineUrl, type ApiErrorBody, type Job } from "./api";
import { go } from "./App";
import Logo from "./components/Logo";
import Problem from "./components/Problem";

const isVideo = (f: File) => f.type.startsWith("video/") || /\.(mp4|mov|m4v|mkv|webm|avi)$/i.test(f.name);

export const stateOf = (j: Job) => {
  if (j.kind !== "remake") return "Not edited yet";
  if (j.status === "running" || j.status === "queued") return j.phase === "study" ? "Reading the reel…" : "Editing…";
  if (j.status === "failed") return "Stopped by a problem";
  if (j.status === "cancelled") return "Stopped";
  return j.phase === "study" ? "Waiting for your clips" : "Edited";
};

/** Open a project. A reel that was only taken apart before becomes one that can be edited. */
export async function open(j: Job) {
  go(j.kind === "remake" ? j.id : (await api.adopt(j.id)).id);
}

/** Choose a reel, or carry on with one. */
export default function Start({ up, jobs, onJobs }: { up: boolean; jobs: Job[]; onJobs: () => void }) {
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const [clips, setClips] = useState<string[]>([]);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (up) api.clips().then((c) => setClips(c.map((x) => x.id))).catch(() => undefined);
  }, [up]);

  async function take(f: File | undefined) {
    if (!f || busy) return;
    if (!isVideo(f)) return setErr({ code: "", message: `${f.name} is not a video.`, fix: "Choose an .mp4 or .mov file." });
    setErr(null);
    setBusy(true);
    const fd = new FormData();
    fd.append("file", f);
    fd.append("name", f.name.replace(/\.[^.]+$/, ""));
    try {
      go((await api.remake(fd)).id);
    } catch (e) {
      setErr(netError(e));
      setBusy(false);
    }
  }

  async function remove(j: Job) {
    if (!confirm(`Delete “${j.title || "this project"}” and its files?`)) return;
    try {
      await api.remove(j.id);
      onJobs();
    } catch (e) {
      setErr(netError(e));
    }
  }

  return (
    <main
      className="mx-auto flex min-h-full max-w-[940px] flex-col px-5 pb-16"
      onDragOver={(e) => {
        e.preventDefault();
        if (up) setDrag(true);
      }}
      onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget as Node) && setDrag(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDrag(false);
        if (up) take(e.dataTransfer.files?.[0]);
      }}
    >
      <div className="flex h-16 items-center gap-2.5 text-[17px] font-semibold">
        <Logo /> ReelForge
      </div>

      <h1 className="mt-8 text-[clamp(30px,4.4vw,46px)] font-semibold leading-[1.08] tracking-[-0.03em]">Recreate any reel with your own clips</h1>
      <p className="mt-3 max-w-[56ch] text-[17px] text-soft">Add a reel. ReelForge tells you what to film, then edits your clips to match it.</p>

      <div className="mt-8">
        {up ? (
          <button type="button" data-testid="reel-drop" disabled={busy} onClick={() => input.current?.click()} className="group block w-full overflow-hidden rounded-2xl bg-black text-white">
            <span className={`flex h-[230px] flex-col items-center justify-center gap-3 transition-colors ${drag ? "bg-blue" : ""}`}>
              <span className={`rounded-xl px-7 py-3.5 text-[18px] font-semibold ${drag ? "" : "bg-blue group-hover:bg-white group-hover:text-ink"}`}>{busy ? "Adding the reel…" : drag ? "Drop it" : "Choose a reel"}</span>
              {!busy && !drag && <span className="text-white/75">or drop a video here</span>}
            </span>
            {clips.length > 0 && (
              <span className="flex h-[58px] gap-0.5 px-0.5 pb-0.5" aria-hidden>
                {[5, 2, 3, 2, 4, 1, 3, 5, 2, 4].map((w, i) => (
                  <img key={i} src={api.clipThumb(clips[i % clips.length])} alt="" width={90} height={56} className="h-full min-w-0 rounded-[4px] object-cover" style={{ flex: w }} />
                ))}
              </span>
            )}
          </button>
        ) : (
          <Offline />
        )}
        <input ref={input} data-testid="reel-input" type="file" accept="video/*" className="hidden" aria-label="Choose a reel" onChange={(e) => take(e.target.files?.[0])} />
      </div>
      <Problem error={err} onClose={() => setErr(null)} className="mt-4 rounded-lg" />

      {up && jobs.length > 0 && (
        <section className="mt-12">
          <h2 className="title">Your projects</h2>
          <ul className="mt-4 grid grid-cols-2 gap-x-5 gap-y-6 sm:grid-cols-3">
            {jobs.map((j) => (
              <li key={j.id} data-testid="project" className="min-w-0">
                <button type="button" className="block w-full text-left" onClick={() => open(j).catch((e) => setErr(netError(e)))}>
                  <span className="block aspect-video overflow-hidden rounded-lg bg-black">
                    {j.has_thumb && <img src={`${api.fileUrl(j.id, "thumb")}?v=${j.finished ?? 0}`} alt="" width={320} height={180} loading="lazy" className="h-full w-full object-cover" />}
                  </span>
                  <span className="mt-2 block truncate font-medium">{j.title || "Reel"}</span>
                </button>
                <div className="flex justify-between gap-3 text-[14px] text-soft">
                  <span className="truncate">{stateOf(j)}</span>
                  {j.status !== "running" && (
                    <button type="button" className="hover:text-now" aria-label={`Delete ${j.title || "project"}`} onClick={() => remove(j)}>
                      Delete
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}

/** The web page, when ReelForge is not running on this computer. */
function Offline() {
  const [url, setUrl] = useState(engineUrl() || DEFAULT_ENGINE);
  return (
    <div data-testid="connect" className="rounded-2xl bg-wash p-7">
      <h2 className="title">Open ReelForge on your computer</h2>
      <p className="mt-2 max-w-[60ch] text-soft">
        Double-click the ReelForge icon on your desktop. This page connects by itself. If your browser asks to access your local network, choose Allow.
      </p>
      {REPO_URL && (
        <p className="mt-3 text-soft">
          Don’t have it yet?{" "}
          <a className="link" href={REPO_URL} target="_blank" rel="noreferrer">
            Install ReelForge
          </a>
        </p>
      )}
      <details className="mt-5 text-[14px] text-soft">
        <summary>Trouble connecting?</summary>
        <p className="mt-2">Use Chrome, Edge or Firefox. If you changed ReelForge’s address, enter it here.</p>
        <div className="mt-2 flex max-w-md gap-2">
          <input aria-label="ReelForge address" data-testid="engine-url" spellCheck={false} className="field" value={url} onChange={(e) => setUrl(e.target.value)} />
          <button type="button" className="btn" onClick={() => setEngineUrl(url)}>
            Save
          </button>
        </div>
      </details>
    </div>
  );
}
