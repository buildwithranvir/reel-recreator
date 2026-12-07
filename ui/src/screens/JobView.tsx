import { useEffect, useRef, useState } from "react";
import { api, ApiError, fmtDate, type ApiErrorBody, type Health, type Job, type LogRow, type StageState } from "../api";
import ErrorBox from "../components/ErrorBox";
import { go } from "../App";
import { Dot } from "../components/Logo";
import LayersPanel from "../components/LayersPanel";

const ORDER = ["import", "probe", "cuts", "transitions", "stems", "beats", "speech", "ocr", "textstyle", "motion", "layers", "inpaint", "timeline"];
const LABEL: Record<string, string> = {
  import: "Import", probe: "Probe", cuts: "Cuts", transitions: "Transitions", stems: "Stems", beats: "Beats",
  speech: "Speech", ocr: "OCR", textstyle: "Text styles", motion: "Keyframes", layers: "Layers + FX",
  inpaint: "Text removal", timeline: "Timeline + exports",
};
const DOWNLOADS: [string, string][] = [
  ["capcut_zip", "CapCut draft (capcut_draft.zip)"],
  ["filmcraft_project", "FilmCraft project (timeline.fcproj)"],
  ["filmcraft_xml", "FilmCraft XML (timeline_filmcraft.xml)"],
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
    pending: "text-neutral-600", running: "text-ember-400", done: "text-emerald-400", skipped: "text-neutral-500",
    failed: "text-red-400", cancelled: "text-amber-400",
  }[s];
}

export default function JobView({ id, health }: { id: string; health: Health | null }) {
  const [job, setJob] = useState<Job | null>(null);
  const [logs, setLogs] = useState<LogRow[]>([]);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const [now, setNow] = useState(Date.now() / 1000);
  const [pane, setPane] = useState<"layers" | "log" | null>(null);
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
    const es = new EventSource(api.eventsUrl(id));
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
  const finished = ORDER.filter((k) => ["done", "skipped", "failed", "cancelled"].includes(job.stages[k]?.status ?? "")).length;
  const pct = job.status === "done" ? 100 : Math.round((finished / ORDER.length) * 100);
  const statusTone =
    job.status === "done" ? "text-emerald-400" : job.status === "failed" ? "text-red-400" : job.status === "cancelled" ? "text-amber-400" : "text-ember-300";
  const layers = job.report?.layers;
  const nLayers = layers ? layers.text.length + layers.overlays.length + layers.regions.length + layers.effects.length : 0;
  const showLayers = (pane ?? (job.status === "done" && layers ? "layers" : "log")) === "layers" && !!layers;

  return (
    <div className="grid h-full grid-cols-1 lg:grid-cols-[minmax(420px,560px)_1fr]">
      <section className="space-y-4 overflow-auto border-r border-neutral-800/80 p-5">
        <div className="card flex items-start gap-4 p-4">
          <div className="h-28 w-16 shrink-0 overflow-hidden rounded-lg bg-neutral-950 ring-1 ring-neutral-800">
            {job.has_thumb && <img src={api.fileUrl(job.id, "thumb")} className="h-full w-full object-cover" alt="" />}
          </div>
          <div className="min-w-0 flex-1 space-y-1.5">
            <div className="truncate text-[15px] font-semibold text-white" title={job.source}>
              {job.title || job.reel_id || job.source}
            </div>
            <div className="truncate font-mono text-[11px] text-neutral-500">{job.source}</div>
            <div className="flex flex-wrap items-center gap-2 text-xs text-neutral-400">
              <span data-testid="job-status" className={`font-semibold uppercase tracking-wide ${statusTone}`}>
                {job.status}
              </span>
              <span className="text-neutral-700">·</span>
              <span className="tabular-nums">{elapsed.toFixed(0)} s</span>
              <span className="text-neutral-700">·</span>
              <span>{job.options.mode} mode</span>
              {job.device && (
                <>
                  <span className="text-neutral-700">·</span>
                  <span>{job.device}</span>
                </>
              )}
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-neutral-800">
              <div
                className={`h-full rounded-full transition-all duration-500 ${job.status === "failed" ? "bg-red-500" : job.status === "done" ? "bg-emerald-500" : "bg-ember-500"}`}
                style={{ width: `${pct}%` }}
              />
            </div>
          </div>
          {active && (
            <button data-testid="cancel" className="btn px-2.5 py-1 text-xs hover:border-red-500 hover:text-red-300" onClick={() => api.cancel(id).then(refresh)}>
              Cancel
            </button>
          )}
        </div>

        {job.error && <ErrorBox error={job.error} title={job.status === "done" ? "Finished with warnings" : undefined} />}

        {job.status === "done" && <Result job={job} health={health} />}

        <div className="card overflow-hidden">
          <div className="eyebrow border-b border-neutral-800 px-4 py-2.5">Stages</div>
          <table className="w-full text-left">
            <tbody>
              {ORDER.map((k) => {
                const s = job.stages[k] ?? { status: "pending", seconds: 0, summary: "", confidence: null };
                const p = job.progress?.[k];
                const secs = s.status === "running" && s.started ? now - s.started : s.seconds;
                return (
                  <tr
                    key={k}
                    data-testid={`stage-${k}`}
                    className={`border-b border-neutral-800/60 align-top last:border-0 ${s.status === "running" ? "bg-ember-500/5" : ""} ${s.status === "skipped" ? "opacity-50" : ""}`}
                  >
                    <td className={`w-8 py-2 pl-4 ${colour(s.status)}`}>{icon(s.status)}</td>
                    <td className="w-28 py-2 font-medium text-neutral-200">{LABEL[k]}</td>
                    <td className="w-14 py-2 text-right tabular-nums text-neutral-500">
                      {s.status === "pending" || s.status === "skipped" ? "" : `${secs.toFixed(1)}s`}
                    </td>
                    <td className="w-12 py-2 text-right tabular-nums">
                      {s.confidence != null && (
                        <span className={s.confidence >= 0.8 ? "text-emerald-400" : s.confidence >= 0.5 ? "text-amber-400" : "text-red-400"}>
                          {s.confidence.toFixed(2)}
                        </span>
                      )}
                    </td>
                    <td className="py-2 pl-3 pr-4 text-neutral-400">
                      {s.status === "running" && p ? (
                        <div className="space-y-1">
                          <div className="h-1 w-full overflow-hidden rounded-full bg-neutral-800">
                            <div className="h-1 rounded-full bg-ember-500 transition-all" style={{ width: `${Math.round(p.progress * 100)}%` }} />
                          </div>
                          <div className="truncate text-xs">{p.message}</div>
                        </div>
                      ) : s.status === "failed" && s.error ? (
                        <span className="text-red-300" title={s.error.fix}>
                          {s.error.message}
                          {s.error.fix && <span className="block text-xs text-neutral-400">Fix: {s.error.fix}</span>}
                        </span>
                      ) : (
                        s.summary || (s.status === "skipped" ? "skipped" : "")
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="flex min-h-[300px] flex-col bg-neutral-950/60">
        <div className="flex items-center gap-1 border-b border-neutral-800/80 px-3 py-2">
          {layers && (
            <button
              data-testid="pane-layers"
              onClick={() => setPane("layers")}
              className={`rounded-md px-2.5 py-1 text-xs font-semibold uppercase tracking-[0.12em] transition-colors ${showLayers ? "bg-neutral-800 text-white" : "text-neutral-500 hover:text-neutral-200"}`}
            >
              Layers <span className="ml-1 tabular-nums text-ember-300">{nLayers}</span>
            </button>
          )}
          <button
            data-testid="pane-log"
            onClick={() => setPane("log")}
            className={`flex items-center gap-2 rounded-md px-2.5 py-1 text-xs font-semibold uppercase tracking-[0.12em] transition-colors ${!showLayers ? "bg-neutral-800 text-white" : "text-neutral-500 hover:text-neutral-200"}`}
          >
            Live log {active && <Dot tone="busy" />}
          </button>
        </div>
        {showLayers && layers && <LayersPanel jobId={job.id} layers={layers} duration={job.duration ?? 0} />}
        <div ref={logRef} data-testid="log" className={`min-h-0 flex-1 overflow-auto px-4 py-3 font-mono text-[11px] leading-relaxed ${showLayers ? "hidden" : ""}`}>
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

function Result({ job, health }: { job: Job; health: Health | null }) {
  const [msg, setMsg] = useState<ApiErrorBody | null>(null);
  const [opening, setOpening] = useState(false);
  const files = job.files ?? {};
  const fc = job.report?.filmcraft_status;
  const hasFc = !!files.filmcraft_project;
  const cc = job.report?.capcut;
  const [ccMsg, setCcMsg] = useState<string | null>(null);
  const fail = (e: unknown) => setMsg(e instanceof ApiError ? e.body : { code: "network", message: String(e), fix: "" });

  return (
    <div className="space-y-4" data-testid="result">
      <div className="card relative overflow-hidden p-5">
        <div className="pointer-events-none absolute -right-16 -top-16 h-48 w-48 rounded-full bg-ember-500/20 blur-3xl" />
        <div className="eyebrow text-emerald-400">Done · editable timeline ready</div>
        {hasFc ? (
          <>
            <div className="mt-1.5 text-lg font-semibold text-white">FilmCraft project</div>
            <div className="font-mono text-[11px] text-neutral-500">exports/timeline.fcproj</div>
            {fc?.ok && (
              <div className="mt-3 flex flex-wrap gap-2 text-xs">
                <span className="chip"><b className="text-neutral-100">{fc.v1_clips}</b> shots on V1</span>
                <span className="chip"><b className="text-neutral-100">{fc.transitions}</b> transitions</span>
                {!!fc.text_layers && <span className="chip" data-testid="fc-text-layers"><b className="text-ember-300">{fc.text_layers}</b> editable text layers</span>}
                {!!fc.keyframes && <span className="chip"><b className="text-neutral-100">{fc.keyframes}</b> keyframes</span>}
                {!!fc.overlays && <span className="chip"><b className="text-neutral-100">{fc.overlays}</b> overlays</span>}
                {!!fc.insets && <span className="chip"><b className="text-neutral-100">{fc.insets}</b> masked insets</span>}
                {Object.entries(fc.caption_tracks ?? {}).map(([n, c]) => (
                  <span key={n} className="chip"><b className="text-neutral-100">{c}</b> {n}</span>
                ))}
                <span className="chip">
                  <Dot tone={fc.offline_media?.length ? "warn" : "ok"} />
                  {fc.offline_media?.length ? `${fc.offline_media.length} media offline` : `${fc.linked_media} media linked`}
                </span>
              </div>
            )}
            <div className="mt-4 flex flex-wrap gap-2">
              {health?.filmcraft && (
                <button
                  className="btn-primary"
                  data-testid="open-filmcraft"
                  disabled={opening}
                  onClick={() => {
                    setOpening(true);
                    setMsg(null);
                    api.openFilmcraft(job.id).catch(fail).finally(() => setTimeout(() => setOpening(false), 4000));
                  }}
                >
                  {opening ? "Opening FilmCraft…" : "Open in FilmCraft"}
                </button>
              )}
              <a className={health?.filmcraft ? "btn" : "btn-primary"} data-testid="download-fcproj" href={api.fileUrl(job.id, "filmcraft_project", true)}>
                Download .fcproj
              </a>
            </div>
          </>
        ) : (
          <>
            <div className="mt-1.5 text-lg font-semibold text-white">Premiere Pro sequence</div>
            <div className="font-mono text-[11px] text-neutral-500">exports/timeline.xml</div>
            {fc && !fc.ok && (
              <div className="mt-2 text-xs text-neutral-500">
                No FilmCraft project: {fc.reason}. FilmCraft can still import timeline.xml (File → Import…).
              </div>
            )}
            <div className="mt-4 flex flex-wrap gap-2">
              <a className="btn-primary" href={api.fileUrl(job.id, "premiere_xml", true)}>
                Download Premiere XML
              </a>
            </div>
          </>
        )}
        <div className="mt-2 flex flex-wrap gap-2">
          <button className="btn" data-testid="open-review" onClick={() => go(`/review/${job.id}`)}>
            Review & correct
          </button>
          {hasFc && (
            <a className="btn" href={api.fileUrl(job.id, "premiere_xml", true)}>
              Premiere XML
            </a>
          )}
          <button className="btn" onClick={() => api.openFolder(job.id).catch(fail)}>
            Open output folder
          </button>
        </div>
        <div className="mt-3 truncate font-mono text-[11px] text-neutral-600" title={job.out_dir ?? ""}>{job.out_dir}</div>
      </div>
      {cc?.ok && (
        <div className="card p-5" data-testid="capcut-card">
          <div className="eyebrow">Also for CapCut</div>
          <div className="mt-1.5 text-lg font-semibold text-white">CapCut draft</div>
          <div className="font-mono text-[11px] text-neutral-500">{cc.name}</div>
          <div className="mt-3 flex flex-wrap gap-1.5 text-xs">
            <span className="chip"><b className="text-neutral-100">{cc.v1_clips}</b> shots</span>
            {!!cc.text_layers && <span className="chip"><b className="text-ember-300">{cc.text_layers}</b> editable text layers</span>}
            {!!cc.keyframes && <span className="chip"><b className="text-neutral-100">{cc.keyframes}</b> keyframes</span>}
            {!!cc.audio_tracks && <span className="chip"><b className="text-neutral-100">{cc.audio_tracks}</b> audio tracks</span>}
            <span className="chip"><Dot tone={cc.installed ? "ok" : "warn"} />{cc.installed ? "in CapCut's Projects" : "not installed"}</span>
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            {health?.capcut && (
              <button
                className="btn-primary"
                data-testid="open-capcut"
                onClick={() => {
                  setMsg(null);
                  api.openCapcut(job.id).then((r) => setCcMsg(`"${r.draft}" is in CapCut's Projects (restart CapCut if it was open).`)).catch(fail);
                }}
              >
                Open in CapCut
              </button>
            )}
            <a className={health?.capcut ? "btn" : "btn-primary"} data-testid="download-capcut" href={api.fileUrl(job.id, "capcut_zip", true)}>
              Download CapCut draft
            </a>
          </div>
          {ccMsg && <div className="mt-2 text-xs text-emerald-400">{ccMsg}</div>}
        </div>
      )}
      <ErrorBox error={msg} />

      {job.report && (
        <div className="card space-y-3 p-4">
          {job.report.cut_beat_summary && (
            <div className="rounded-lg bg-neutral-950/60 px-3 py-2 text-neutral-200">{job.report.cut_beat_summary}.</div>
          )}
          <table className="w-full text-left text-xs">
            <thead className="eyebrow">
              <tr>
                <th className="pb-1.5">Reconstructed</th>
                <th className="pb-1.5">Reliability</th>
              </tr>
            </thead>
            <tbody>
              {job.report.reconstructed.map((r) => (
                <tr key={r.layer} className="border-t border-neutral-800/60 align-top">
                  <td className="py-1.5 pr-3 text-neutral-200">
                    {r.layer}
                    <div className="text-neutral-500">{r.how}</div>
                  </td>
                  <td className="py-1.5 text-neutral-400">{r.reliability}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!!job.report.filmcraft_import?.length && (
            <Steps title="Open in FilmCraft" steps={job.report.filmcraft_import} open />
          )}
          <Steps title="Open in Premiere Pro" steps={job.report.premiere_import} />
          <details className="text-xs text-neutral-400">
            <summary className="cursor-pointer font-medium text-neutral-300">Not reconstructed</summary>
            <ul className="ml-4 mt-1.5 list-disc space-y-1">
              {job.report.not_reconstructed.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ul>
          </details>
        </div>
      )}

      <div className="card p-4">
        <div className="eyebrow mb-2">All files</div>
        <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
          {DOWNLOADS.filter(([k]) => files[k]).map(([k, label]) => (
            <a key={k} className="truncate text-ember-300 hover:text-ember-200 hover:underline" href={api.fileUrl(job.id, k, true)}>
              {label}
            </a>
          ))}
        </div>
        <div className="mt-3 text-[11px] text-neutral-600">Finished {fmtDate(job.finished)}</div>
      </div>
    </div>
  );
}

function Steps({ title, steps, open }: { title: string; steps: string[]; open?: boolean }) {
  return (
    <details className="text-xs text-neutral-400" open={open}>
      <summary className="cursor-pointer font-medium text-neutral-300">{title}</summary>
      <ol className="ml-4 mt-1.5 list-decimal space-y-1">
        {steps.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ol>
    </details>
  );
}
