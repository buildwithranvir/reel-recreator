import { useEffect, useRef, useState } from "react";
import { api, ApiError, fmtDate, type ApiErrorBody, type Health, type Job, type LogRow, type StageState } from "../api";
import ErrorBox from "../components/ErrorBox";
import { go } from "../App";

const ORDER = ["download", "probe", "cuts", "transitions", "stems", "beats", "speech", "ocr", "motion", "inpaint", "timeline"];
const LABEL: Record<string, string> = {
  download: "Download", probe: "Probe", cuts: "Cuts", transitions: "Transitions", stems: "Stems", beats: "Beats",
  speech: "Speech", ocr: "OCR", motion: "Zoom/pan", inpaint: "Inpaint", timeline: "Timeline + exports",
};
const DOWNLOADS: [string, string][] = [
  ["premiere_xml", "Premiere XML (timeline.xml)"],
  ["premiere_xml_otio", "Premiere XML via OTIO (fallback)"],
  ["captions_srt", "captions.srt (OCR)"],
  ["transcript_srt", "transcript.srt (Whisper)"],
  ["otio", "timeline.otio"],
  ["fcpxml", "timeline.fcpxml (FCP X / Resolve)"],
  ["beats_csv", "beats.csv"],
  ["text_events", "text_events.json"],
  ["motion_json", "motion.json"],
  ["report_md", "report.md"],
  ["report_json", "report.json"],
  ["music", "stems/music.wav"],
  ["vocals", "stems/vocals.wav"],
  ["drums", "stems/drums.wav"],
  ["bass", "stems/bass.wav"],
  ["other", "stems/other.wav"],
  ["clean", "media/clean.mp4"],
];

function icon(s: StageState["status"]) {
  return { pending: "○", running: "◐", done: "●", skipped: "–", failed: "✕", cancelled: "■" }[s];
}
function colour(s: StageState["status"]) {
  return {
    pending: "text-neutral-600", running: "text-sky-400", done: "text-emerald-400", skipped: "text-neutral-500",
    failed: "text-red-400", cancelled: "text-amber-400",
  }[s];
}

export default function JobView({ id }: { id: string; health: Health | null }) {
  const [job, setJob] = useState<Job | null>(null);
  const [logs, setLogs] = useState<LogRow[]>([]);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const [now, setNow] = useState(Date.now() / 1000);
  const logRef = useRef<HTMLDivElement>(null);

  async function refresh() {
    try {
      setJob(await api.job(id));
    } catch (ex) {
      setErr(ex instanceof ApiError ? ex.body : { code: "network", message: String(ex), fix: "" });
    }
  }

  useEffect(() => {
    refresh();
    setLogs([]);
    const es = new EventSource(`/api/jobs/${id}/events`);
    es.addEventListener("state", (e) => {
      const s = JSON.parse((e as MessageEvent).data);
      setJob((j) => (j ? { ...j, status: s.status, stages: s.stages, error: s.error, progress: s.progress, reel_id: s.reel_id } : j));
    });
    es.addEventListener("log", (e) => {
      const row = JSON.parse((e as MessageEvent).data) as LogRow;
      setLogs((l) => (l.length && l[l.length - 1].seq >= row.seq ? l : [...l, row]));
    });
    es.addEventListener("end", () => {
      es.close();
      refresh();
    });
    es.onerror = () => {
      /* EventSource retries on its own; final state is fetched on 'end' */
    };
    const t = setInterval(() => setNow(Date.now() / 1000), 500);
    return () => {
      es.close();
      clearInterval(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  useEffect(() => {
    const el = logRef.current;
    if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 80) el.scrollTop = el.scrollHeight;
  }, [logs]);

  if (!job) return <div className="p-6">{err ? <ErrorBox error={err} /> : "Loading…"}</div>;

  const active = job.status === "queued" || job.status === "running";
  const elapsed = job.started ? (job.finished ?? now) - job.started : 0;

  return (
    <div className="grid h-full grid-cols-[minmax(380px,520px)_1fr] gap-0">
      <section className="space-y-3 overflow-auto border-r border-neutral-800 p-4">
        <div className="flex items-start gap-3">
          {job.has_thumb && <img src={api.fileUrl(job.id, "thumb")} className="h-24 rounded" alt="" />}
          <div className="min-w-0 flex-1">
            <div className="truncate font-medium text-white" title={job.source}>
              {job.title || job.reel_id || job.source}
            </div>
            <div className="truncate text-xs text-neutral-500">{job.source}</div>
            <div className="mt-1 text-xs text-neutral-400">
              <span data-testid="job-status" className={job.status === "done" ? "text-emerald-400" : job.status === "failed" ? "text-red-400" : ""}>
                {job.status}
              </span>{" "}
              · {elapsed.toFixed(0)} s · {job.options.mode} · {job.device ?? ""}
            </div>
          </div>
          {active && (
            <button data-testid="cancel" className="rounded border border-neutral-700 px-2 py-1 hover:border-red-500 hover:text-red-300" onClick={() => api.cancel(id).then(refresh)}>
              Cancel
            </button>
          )}
        </div>

        {job.error && <ErrorBox error={job.error} title={job.status === "done" ? "Finished with warnings" : undefined} />}

        <table className="w-full text-left">
          <tbody>
            {ORDER.map((k) => {
              const s = job.stages[k] ?? { status: "pending", seconds: 0, summary: "", confidence: null };
              const p = job.progress?.[k];
              const secs = s.status === "running" && s.started ? now - s.started : s.seconds;
              return (
                <tr key={k} data-testid={`stage-${k}`} className="border-b border-neutral-900 align-top">
                  <td className={`w-5 py-1.5 ${colour(s.status)}`}>{icon(s.status)}</td>
                  <td className="w-28 py-1.5">{LABEL[k]}</td>
                  <td className="w-14 py-1.5 text-right tabular-nums text-neutral-500">{s.status === "pending" || s.status === "skipped" ? "" : `${secs.toFixed(1)}s`}</td>
                  <td className="w-12 py-1.5 text-right tabular-nums">
                    {s.confidence != null && (
                      <span className={s.confidence >= 0.8 ? "text-emerald-400" : s.confidence >= 0.5 ? "text-amber-400" : "text-red-400"}>
                        {s.confidence.toFixed(2)}
                      </span>
                    )}
                  </td>
                  <td className="py-1.5 pl-3 text-neutral-400">
                    {s.status === "running" && p ? (
                      <div>
                        <div className="h-1 w-full rounded bg-neutral-800">
                          <div className="h-1 rounded bg-sky-500" style={{ width: `${Math.round(p.progress * 100)}%` }} />
                        </div>
                        <div className="truncate text-xs">{p.message}</div>
                      </div>
                    ) : s.status === "failed" && s.error ? (
                      <span className="text-red-300" title={s.error.fix}>
                        {s.error.message}
                        {s.error.fix && <span className="block text-xs text-neutral-400">Fix: {s.error.fix}</span>}
                      </span>
                    ) : (
                      s.summary
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>

        {job.status === "done" && <Result job={job} />}
      </section>

      <section className="flex min-h-0 flex-col">
        <div className="border-b border-neutral-800 px-3 py-1.5 text-xs text-neutral-500">Log</div>
        <div ref={logRef} data-testid="log" className="min-h-0 flex-1 overflow-auto px-3 py-2 font-mono text-[11px] leading-relaxed">
          {logs.map((l) => (
            <div key={l.seq} className={l.level === "ERROR" ? "text-red-400" : l.level === "WARNING" ? "text-amber-300" : "text-neutral-400"}>
              <span className="text-neutral-600">{new Date(l.ts * 1000).toLocaleTimeString()} </span>
              {l.message}
            </div>
          ))}
          {!logs.length && <div className="text-neutral-600">{active ? "Waiting for output…" : "No log lines."}</div>}
        </div>
      </section>
    </div>
  );
}

function Result({ job }: { job: Job }) {
  const [msg, setMsg] = useState<ApiErrorBody | null>(null);
  const files = job.files ?? {};
  return (
    <div className="space-y-3 rounded border border-neutral-800 p-3" data-testid="result">
      <div className="flex flex-wrap gap-2">
        <button
          className="rounded bg-sky-600 px-3 py-1.5 font-medium text-white hover:bg-sky-500"
          data-testid="open-review"
          onClick={() => go(`/review/${job.id}`)}
        >
          Review
        </button>
        <a className="rounded border border-neutral-700 px-3 py-1.5 hover:border-neutral-500" href={api.fileUrl(job.id, "premiere_xml", true)}>
          Download Premiere XML
        </a>
        <button
          className="rounded border border-neutral-700 px-3 py-1.5 hover:border-neutral-500"
          onClick={() => api.openFolder(job.id).catch((e) => setMsg(e instanceof ApiError ? e.body : null))}
        >
          Open output folder
        </button>
      </div>
      <ErrorBox error={msg} />
      <div className="text-xs text-neutral-500">{job.out_dir}</div>

      {job.report && (
        <>
          {job.report.cut_beat_summary && <div className="text-neutral-300">{job.report.cut_beat_summary}.</div>}
          <table className="w-full text-left text-xs">
            <thead className="text-neutral-500">
              <tr>
                <th className="py-1">Reconstructed</th>
                <th>Reliability</th>
              </tr>
            </thead>
            <tbody>
              {job.report.reconstructed.map((r) => (
                <tr key={r.layer} className="border-t border-neutral-900 align-top">
                  <td className="py-1 pr-2 text-neutral-300">
                    {r.layer}
                    <div className="text-neutral-600">{r.how}</div>
                  </td>
                  <td className="py-1 text-neutral-400">{r.reliability}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <details className="text-xs text-neutral-400">
            <summary className="cursor-pointer text-neutral-300">Open in Premiere Pro</summary>
            <ol className="ml-4 mt-1 list-decimal space-y-1">
              {job.report.premiere_import.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ol>
          </details>
          <details className="text-xs text-neutral-400">
            <summary className="cursor-pointer text-neutral-300">Not reconstructed</summary>
            <ul className="ml-4 mt-1 list-disc space-y-1">
              {job.report.not_reconstructed.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ul>
          </details>
        </>
      )}

      <div>
        <div className="mb-1 text-xs text-neutral-500">Downloads</div>
        <div className="grid grid-cols-2 gap-x-3 gap-y-0.5 text-xs">
          {DOWNLOADS.filter(([k]) => files[k]).map(([k, label]) => (
            <a key={k} className="truncate text-sky-400 hover:underline" href={api.fileUrl(job.id, k, true)}>
              {label}
            </a>
          ))}
        </div>
      </div>
      <div className="text-xs text-neutral-600">Finished {fmtDate(job.finished)}</div>
    </div>
  );
}
