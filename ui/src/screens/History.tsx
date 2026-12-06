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

  return (
    <div className="mx-auto max-w-5xl space-y-4 px-6 py-8">
      <h1 className="text-2xl font-semibold tracking-tight text-white">History</h1>
      <ErrorBox error={err} />
      {jobs && !jobs.length && (
        <div className="card p-8 text-center text-neutral-500">
          No jobs yet. <a className="text-ember-300 hover:underline" href="#/new">Start one</a>.
        </div>
      )}
      <div className="card divide-y divide-neutral-800/60 overflow-hidden">
        {jobs?.map((j) => (
          <div key={j.id} data-testid="history-row" className="flex items-center gap-3 px-4 py-2.5 transition-colors hover:bg-neutral-800/30">
            <div className="h-16 w-9 shrink-0 overflow-hidden rounded-md bg-neutral-950 ring-1 ring-neutral-800">
              {j.has_thumb && <img src={api.fileUrl(j.id, "thumb")} className="h-full w-full object-cover" alt="" />}
            </div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-neutral-100">{j.title || j.reel_id || j.source}</div>
              <div className="truncate text-xs text-neutral-500">
                {fmtDate(j.created)} · {j.duration ? `${j.duration.toFixed(1)} s` : "-"} · {j.options.mode}
              </div>
            </div>
            <span
              className={`w-20 text-xs ${
                j.status === "done" ? "text-emerald-400" : j.status === "failed" ? "text-red-400" : "text-neutral-400"
              }`}
            >
              {j.status}
            </span>
            <button className="btn px-2.5 py-1 text-xs" onClick={() => go(`/job/${j.id}`)}>
              Open
            </button>
            {j.status === "done" && (
              <button className="btn px-2.5 py-1 text-xs" onClick={() => go(`/review/${j.id}`)}>
                Review
              </button>
            )}
            <button
              className="btn px-2.5 py-1 text-xs text-neutral-500 hover:border-red-600 hover:text-red-300"
              disabled={j.status === "running"}
              onClick={() => del(j)}
            >
              Delete
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
