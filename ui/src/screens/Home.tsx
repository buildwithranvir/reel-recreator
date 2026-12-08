import { useEffect, useRef, useState } from "react";
import { api, ApiError, type ApiErrorBody, type Job } from "../api";
import ErrorBox from "../components/ErrorBox";
import HowItWorks from "../components/HowItWorks";
import { go } from "../App";

const isVideo = (f: File) => f.type.startsWith("video/") || /\.(mp4|mov|m4v|mkv|webm|avi)$/i.test(f.name);

export const stateOf = (j: Job) => {
  if (j.status === "running" || j.status === "queued") return j.kind !== "remake" ? "Separating layers" : j.phase === "study" ? "Reading the reel" : "Editing";
  if (j.status === "failed") return "Did not finish";
  if (j.status === "cancelled") return "Stopped";
  return j.kind !== "remake" ? "Layers ready" : j.phase === "study" ? "Waiting for your clips" : "Edit ready";
};

/** Drop a reel; open a project. */
export default function Home() {
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const fail = (e: unknown) => setErr(e instanceof ApiError ? e.body : { code: "network", message: "ReelForge is not answering.", fix: "Start ReelForge again." });

  const load = () => api.jobs().then(setJobs).catch(fail);
  useEffect(() => {
    load();
    const t = window.setInterval(() => api.jobs().then(setJobs).catch(() => undefined), 5000);
    return () => window.clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function take(f: File | undefined) {
    if (!f || busy) return;
    if (!isVideo(f)) return setErr({ code: "not_video", message: `${f.name} is not a video.`, fix: "Use an .mp4 or .mov file." });
    setErr(null);
    setBusy(true);
    const fd = new FormData();
    fd.append("file", f);
    fd.append("name", f.name.replace(/\.[^.]+$/, ""));
    try {
      go(`/project/${(await api.remake(fd)).id}`);
    } catch (e) {
      fail(e);
      setBusy(false);
    }
  }

  async function remove(j: Job) {
    if (!confirm(`Delete "${j.title || "this project"}" and its files?`)) return;
    try {
      await api.remove(j.id);
      load();
    } catch (e) {
      fail(e);
    }
  }

  return (
    <div
      className="min-h-full px-5 pb-20 pt-10 lg:px-12 lg:pt-14"
      onDragOver={(e) => {
        e.preventDefault();
        setDrag(true);
      }}
      onDragLeave={(e) => e.currentTarget === e.target && setDrag(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDrag(false);
        take(e.dataTransfer.files?.[0]);
      }}
    >
      <div className="grid items-end gap-x-16 gap-y-8 lg:grid-cols-[1fr_440px]">
        <div>
          <h1 className="poster text-[clamp(44px,6.4vw,92px)]">
            Recreate any reel
            <br />
            with your clips
          </h1>
          <p className="mt-5 max-w-[50ch] text-[17px] leading-snug text-neutral-300">
            Same song, same cuts, same captions. Edited with your own footage, on this computer.
          </p>
        </div>
        <div>
          <button
            type="button"
            data-testid="reel-drop"
            disabled={busy}
            onClick={() => input.current?.click()}
            className={`film block w-full ${drag || busy ? "film-run" : ""}`}
          >
            <span className={`mx-1.5 flex aspect-[16/8] flex-col items-center justify-center rounded-[4px] text-ink transition-colors ${drag ? "bg-white" : "bg-go hover:bg-white"}`}>
              <span className="text-[22px] font-semibold">{busy ? "Loading the reel" : drag ? "Let go to start" : "Choose a reel"}</span>
              <span className="mt-0.5 text-[15px]">{busy ? "One moment" : "or drop the video anywhere"}</span>
            </span>
          </button>
          <input ref={input} data-testid="reel-input" type="file" accept="video/*" className="hidden" onChange={(e) => take(e.target.files?.[0])} />
        </div>
      </div>
      <div className="mt-6 empty:hidden">
        <ErrorBox error={err} />
      </div>

      <div className="mt-14">
        <HowItWorks />
      </div>

      {!!jobs?.length && (
        <section className="mt-16">
          <h2 className="heading">Your projects</h2>
          <ul className="mt-5 grid grid-cols-2 gap-x-5 gap-y-7 md:grid-cols-3 xl:grid-cols-5">
            {jobs.map((j) => (
              <li key={j.id} data-testid="project" className="group min-w-0">
                <a href={`#/project/${j.id}`} className="block">
                  <div className="aspect-video overflow-hidden rounded-[4px] bg-film">
                    {j.has_thumb && <img src={`${api.fileUrl(j.id, "thumb")}?v=${j.finished ?? 0}`} alt="" loading="lazy" className="h-full w-full object-cover transition-opacity group-hover:opacity-80" />}
                  </div>
                  <div className="mt-2 truncate font-semibold text-white">{j.title || j.reel_id || "Reel"}</div>
                </a>
                <div className="flex justify-between gap-2 text-[14px] text-neutral-300">
                  <span className="truncate">{stateOf(j)}</span>
                  {j.status !== "running" && (
                    <button className="text-neutral-400 hover:text-ember-300" onClick={() => remove(j)} aria-label={`Delete ${j.title || "project"}`}>
                      Delete
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
