import { useRef, useState } from "react";
import { api, ApiError, type ApiErrorBody, type Health } from "../api";
import ErrorBox from "../components/ErrorBox";
import { go } from "../App";

export default function NewJob({ health }: { health: Health | null }) {
  const [path, setPath] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<"fast" | "full">("full");
  const [inpaint, setInpaint] = useState(false);
  const [applyMotion, setApplyMotion] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const [drag, setDrag] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const gpu = health?.has_gpu ?? false;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    if (!file && !path.trim()) {
      setErr({ code: "no_input", message: "Choose your downloaded reel video, or paste its file path.", fix: "" });
      return;
    }
    const fd = new FormData();
    if (file) fd.append("file", file);
    else fd.append("path", path.trim());
    fd.append("mode", mode);
    fd.append("inpaint", String(inpaint));
    fd.append("apply_motion", String(applyMotion));
    setBusy(true);
    try {
      const { id } = await api.create(fd);
      go(`/job/${id}`);
    } catch (ex) {
      setErr(ex instanceof ApiError ? ex.body : { code: "network", message: String(ex), fix: "Is `reelforge ui` still running?" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="mx-auto max-w-2xl space-y-4 p-6">
      <h1 className="text-base font-semibold text-white">New job</h1>

      <div
        data-testid="dropzone"
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          const f = e.dataTransfer.files?.[0];
          if (f) setFile(f);
        }}
        onClick={() => fileInput.current?.click()}
        className={`cursor-pointer rounded border border-dashed px-3 py-10 text-center ${drag ? "border-sky-500 bg-sky-950/30" : "border-neutral-700 hover:border-neutral-500"}`}
      >
        {file ? (
          <span>
            <span className="text-white">{file.name}</span> · {(file.size / 1e6).toFixed(1)} MB{" "}
            <button
              type="button"
              className="ml-2 text-neutral-400 underline"
              onClick={(e) => {
                e.stopPropagation();
                setFile(null);
              }}
            >
              clear
            </button>
          </span>
        ) : (
          <span className="text-neutral-400">
            Drop your downloaded reel here, or click to choose
            <span className="block text-xs text-neutral-500">.mp4, .mov, .mkv, .webm</span>
          </span>
        )}
        <input
          ref={fileInput}
          data-testid="file-input"
          type="file"
          accept="video/*,.mp4,.mov,.m4v,.mkv,.webm,.avi"
          className="hidden"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        />
      </div>

      <label className="block space-y-1">
        <span className="text-neutral-400">…or the video's path on this computer</span>
        <input
          data-testid="path-input"
          className="w-full rounded border border-neutral-800 bg-neutral-900 px-3 py-2 outline-none focus:border-neutral-600 disabled:opacity-40"
          placeholder="C:\Users\you\Downloads\reel.mp4"
          value={path}
          disabled={!!file}
          onChange={(e) => setPath(e.target.value)}
        />
        <span className="text-xs text-neutral-500">Uses the file in place, without copying it through the browser (handy for big files).</span>
      </label>

      <fieldset className="grid grid-cols-3 gap-4 rounded border border-neutral-800 p-3">
        <div className="space-y-1">
          <div className="text-neutral-400">Mode</div>
          <div className="flex gap-3">
            {(["fast", "full"] as const).map((m) => (
              <label key={m} className="flex items-center gap-1.5">
                <input type="radio" name="mode" data-testid={`mode-${m}`} checked={mode === m} onChange={() => setMode(m)} />
                {m}
              </label>
            ))}
          </div>
          <div className="text-xs text-neutral-500">
            {mode === "fast" ? "Whisper turbo, OCR 2 fps, no zoom/pan" : "Whisper large-v3, OCR 5 fps, zoom/pan"}
          </div>
        </div>
        <div className="space-y-1">
          <div className="text-neutral-400">Remove captions</div>
          <label
            className={`flex items-center gap-1.5 ${gpu ? "" : "opacity-40"}`}
            title={gpu ? "ProPainter: paints out burned-in captions into media/clean.mp4 (non-commercial licence)" : "Needs a CUDA GPU — none detected"}
          >
            <input type="checkbox" data-testid="inpaint" disabled={!gpu} checked={inpaint} onChange={(e) => setInpaint(e.target.checked)} />
            clean.mp4
          </label>
          <div className="text-xs text-neutral-500">{gpu ? "Slow (minutes); non-commercial licence" : "Disabled: no GPU"}</div>
        </div>
        <div className="space-y-1">
          <div className="text-neutral-400">Zoom/pan keyframes</div>
          <label className="flex items-center gap-1.5">
            <input type="checkbox" data-testid="apply-motion" checked={applyMotion} onChange={(e) => setApplyMotion(e.target.checked)} />
            write into XML
          </label>
          <div className="text-xs text-neutral-500">Experimental; always listed as markers</div>
        </div>
      </fieldset>

      <ErrorBox error={err} />

      <button
        type="submit"
        data-testid="submit"
        disabled={busy}
        className="rounded bg-sky-600 px-4 py-2 font-medium text-white hover:bg-sky-500 disabled:opacity-50"
      >
        {busy ? "Starting…" : "Start"}
      </button>
    </form>
  );
}
