import { useEffect, useState } from "react";
import { api, ApiError, fmtDate, type ApiErrorBody, type Job } from "../api";
import ErrorBox from "../components/ErrorBox";
import { go } from "../App";

export default function History() {
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [err, setErr] = useState<ApiErrorBody | null>(null);

  const load = () =>
    api
      .jobs()
      .then(setJobs)
      .catch((e) => setErr(e instanceof ApiError ? e.body : { code: "network", message: String(e), fix: "" }));

  useEffect(() => {
    load();
  }, []);

  async function del(j: Job) {
    if (!confirm(`Delete job and its output folder?\n${j.out_dir ?? ""}`)) return;
    try {
      await api.remove(j.id);
      load();
    } catch (e) {
      setErr(e instanceof ApiError ? e.body : null);
    }
  }

  const tone = (st: Job["status"]) =>
    st === "done" ? "bg-emerald-500/15 text-emerald-300" : st === "failed" ? "bg-red-500/15 text-red-300" : st === "running" || st === "queued" ? "bg-ember-500/15 text-ember-300" : "bg-neutral-800 text-neutral-400";

  return (
    <div className="mx-auto max-w-6xl space-y-5 px-6 py-8">
      <div className="flex items-end justify-between gap-4">
        <div>
          <div className="eyebrow">Your reels</div>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight text-white">Projects</h1>
        </div>
        <a href="#/new" className="btn-primary">
          New job <span aria-hidden>→</span>
        </a>
      </div>
      <ErrorBox error={err} />
      {jobs && !jobs.length && (
        <div className="card p-10 text-center text-neutral-500">
          No projects yet. <a className="text-ember-300 hover:underline" href="#/new">Rebuild your first reel</a>.
        </div>
      )}
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
        {jobs?.map((j) => (
          <div key={j.id} data-testid="history-row" className="card group flex flex-col overflow-hidden transition-colors hover:border-neutral-700">
            <button className="relative aspect-[9/16] w-full overflow-hidden bg-neutral-950" onClick={() => go(`/job/${j.id}`)} title="Open">
              {j.has_thumb ? (
                <img src={api.fileUrl(j.id, "thumb")} className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-[1.03]" alt="" />
              ) : (
                <div className="grid h-full place-items-center text-neutral-700">no preview</div>
              )}
              <span className={`absolute left-2 top-2 rounded-md px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide backdrop-blur ${tone(j.status)}`}>
                {j.status}
              </span>
              {j.duration ? (
                <span className="absolute bottom-2 right-2 rounded bg-black/60 px-1.5 py-0.5 text-[10px] tabular-nums text-neutral-200">
                  {j.duration.toFixed(1)} s
                </span>
              ) : null}
            </button>
            <div className="flex flex-1 flex-col gap-2 p-3">
              <div className="truncate text-[13px] font-medium text-neutral-100" title={j.source}>
                {j.title || j.reel_id || j.source}
              </div>
              <div className="truncate text-[11px] text-neutral-500">
                {fmtDate(j.created)} · {j.options.mode}
              </div>
              <div className="mt-auto flex gap-1.5">
                {j.status === "done" && (
                  <button className="btn flex-1 px-2 py-1 text-xs" onClick={() => go(`/review/${j.id}`)}>
                    Review
                  </button>
                )}
                <button className="btn flex-1 px-2 py-1 text-xs" onClick={() => go(`/job/${j.id}`)}>
                  Open
                </button>
                <button
                  className="btn px-2 py-1 text-xs text-neutral-500 hover:border-red-600 hover:text-red-300"
                  disabled={j.status === "running"}
                  onClick={() => del(j)}
                  title="Delete job and output folder"
                >
                  ✕
                </button>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
