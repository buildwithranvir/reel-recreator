import { useEffect, useState } from "react";
import { api, ApiError, type ApiErrorBody, type Health, type Job } from "../api";
import ErrorBox from "../components/ErrorBox";
import LayersPanel from "../components/LayersPanel";
import { Toggle } from "../components/Toggle";

const LABEL: Record<string, string> = {
  import: "Open the reel", probe: "Check the video", cuts: "Find every cut", transitions: "Name the transitions", stems: "Separate the music and vocals",
  beats: "Find the beat", speech: "Listen to the words", ocr: "Read the captions", textstyle: "Match the fonts", motion: "Measure the zooms",
  layers: "Find stickers and effects", inpaint: "Remove the original text", timeline: "Write the projects",
};
const SOUND: [string, string][] = [["vocals", "Vocals"], ["music", "Music, no vocals"], ["drums", "Drums"], ["bass", "Bass"], ["other", "Other instruments"]];
const FILES: [string, string][] = [
  ["capcut_zip", "CapCut project"], ["premiere_xml", "Premiere Pro sequence"], ["fcpxml", "Final Cut or Resolve"], ["filmcraft_project", "FilmCraft project"],
  ["captions_srt", "Captions (.srt)"], ["transcript_srt", "Spoken words (.srt)"], ["clean", "Video without its text"], ["beats_csv", "Beat times"], ["report_md", "Full report"],
];

/** The reel's layers, separated. job: the project; its layers are made by a job of their own (or it is that job). */
export default function Layers({ project, health, onChange }: { project: Job; health: Health | null; onChange: () => void }) {
  const jid = project.kind === "remake" ? project.layers_job : project.id;
  return jid ? <Made key={jid} id={jid} health={health} /> : <Start project={project} health={health} onChange={onChange} />;
}

function Start({ project, health, onChange }: { project: Job; health: Health | null; onChange: () => void }) {
  const [clean, setClean] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiErrorBody | null>(null);

  async function start() {
    setBusy(true);
    try {
      await api.startLayers(project.id, clean);
      onChange();
    } catch (e) {
      setErr(e instanceof ApiError ? e.body : { code: "network", message: "ReelForge is not answering.", fix: "Start ReelForge again." });
      setBusy(false);
    }
  }

  return (
    <div className="max-w-2xl">
      <h2 className="heading">Separate the original reel</h2>
      <p className="mt-2 text-[16px] leading-relaxed text-neutral-300">
        Get its music and vocals as separate sounds, its captions as editable text in the same font, and every shot on a timeline for CapCut or Premiere Pro.
      </p>
      {health?.has_gpu && (
        <label className="mt-6 flex items-center gap-3 text-[15px]">
          <Toggle label="Remove the text from the video" on={clean} onChange={setClean} />
          <span>
            Remove the text from the video <span className="text-neutral-400">adds several minutes</span>
          </span>
        </label>
      )}
      <button data-testid="start-layers" className="btn-primary mt-6" disabled={busy} onClick={start}>
        {busy ? "Starting" : "Separate the layers"}
      </button>
      <div className="mt-4 empty:hidden">
        <ErrorBox error={err} />
      </div>
    </div>
  );
}

function Made({ id, health }: { id: string; health: Health | null }) {
  const [job, setJob] = useState<Job | null>(null);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const [note, setNote] = useState("");
  const fail = (e: unknown) => setErr(e instanceof ApiError ? e.body : { code: "network", message: "ReelForge is not answering.", fix: "Start ReelForge again." });

  useEffect(() => {
    const refresh = () => api.job(id).then(setJob).catch(fail);
    refresh();
    const es = new EventSource(api.eventsUrl(id));
    es.addEventListener("state", (e) => {
      const s = JSON.parse((e as MessageEvent).data);
      setJob((j) => (j ? { ...j, status: s.status, stages: s.stages, error: s.error, progress: s.progress } : j));
    });
    es.addEventListener("end", () => {
      es.close();
      refresh();
    });
    return () => es.close();
  }, [id]);

  if (!job) return err ? <ErrorBox error={err} /> : <p className="text-neutral-300">Loading…</p>;
  const files = job.files ?? {};

  if (job.status !== "done")
    return (
      <div className="max-w-2xl">
        <ErrorBox error={err ?? job.error} />
        <p data-testid="layers-status" className="mb-4 text-[16px] text-neutral-300">
          {job.status === "queued" ? "Waiting for its turn." : job.status === "running" ? "Separating. You can leave this page." : job.status === "cancelled" ? "Stopped." : "This did not finish."}
        </p>
        <ol>
          {Object.keys(LABEL).map((k) => {
            const s = job.stages[k];
            const p = job.progress?.[k];
            const on = s?.status === "running";
            return (
              <li key={k} data-testid={`stage-${k}`} className={`flex items-center gap-3 px-3 py-1.5 text-[15px] ${on ? "bg-film" : ""}`}>
                <span className={`h-2 w-2 shrink-0 rounded-full ${on ? "animate-pulse bg-go" : s?.status === "done" ? "bg-emerald-400" : s?.status === "failed" ? "bg-red-400" : "bg-neutral-700"}`} aria-hidden />
                <span className={on ? "font-semibold text-white" : "text-neutral-300"}>{LABEL[k]}</span>
                <span className="ml-auto tabular-nums text-[13px] text-neutral-400">{on && p ? `${Math.round(p.progress * 100)}%` : s?.status === "skipped" ? "Skipped" : ""}</span>
              </li>
            );
          })}
        </ol>
        {(job.status === "running" || job.status === "queued") && (
          <button className="btn mt-5" onClick={() => api.cancel(id).catch(fail)}>
            Stop
          </button>
        )}
      </div>
    );

  const sounds = SOUND.filter(([k]) => files[k]);
  return (
    <div data-testid="layers" className="space-y-12">
      <ErrorBox error={err} />
      <section>
        <div className="flex flex-wrap items-center gap-3">
          {files.capcut_zip && health?.capcut && (
            <button
              className="btn-primary"
              onClick={() => {
                setErr(null);
                api.openCapcut(id).then((r) => setNote(`"${r.draft}" is in CapCut now. Restart CapCut if it was open.`)).catch(fail);
              }}
            >
              Open in CapCut
            </button>
          )}
          <a className="btn" data-testid="open-review" href={`#/review/${id}`}>
            Check and correct
          </a>
          <button className="btn" onClick={() => api.openFolder(id).catch(fail)}>
            Open the folder
          </button>
          <span role="status" className="text-[15px] text-go">
            {note}
          </span>
        </div>
      </section>

      {!!sounds.length && (
        <section>
          <h2 className="heading">Sound</h2>
          <ul className="mt-3 max-w-3xl">
            {sounds.map(([k, label]) => (
              <li key={k} className="grid items-center gap-x-5 gap-y-1 border-t border-neutral-800 py-3 sm:grid-cols-[170px_1fr_90px]">
                <span className="text-[16px] text-white">{label}</span>
                <audio controls preload="none" src={api.fileUrl(id, k)} className="h-9 w-full" aria-label={label} />
                <a className="text-[15px] text-neutral-200 underline underline-offset-4 hover:text-white sm:text-right" href={api.fileUrl(id, k, true)}>
                  Download
                </a>
              </li>
            ))}
          </ul>
        </section>
      )}

      {job.report?.layers && (
        <section>
          <h2 className="heading">Text, stickers and effects</h2>
          <div className="mt-3 max-h-[560px] overflow-auto rounded-[4px] bg-neutral-900">
            <LayersPanel jobId={id} layers={job.report.layers} duration={job.duration ?? 0} />
          </div>
        </section>
      )}

      <section>
        <h2 className="heading">Files</h2>
        <ul className="mt-3 grid max-w-3xl gap-x-10 sm:grid-cols-2">
          {FILES.filter(([k]) => files[k]).map(([k, label]) => (
            <li key={k} className="flex justify-between gap-3 border-t border-neutral-800 py-2.5 text-[15px]">
              <span className="text-neutral-100">{label}</span>
              <a className="text-neutral-200 underline underline-offset-4 hover:text-white" href={api.fileUrl(id, k, true)}>
                Download
              </a>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
