import { useRef, useState } from "react";
import { api, ApiError, type ApiErrorBody, type Health } from "../api";
import ErrorBox from "../components/ErrorBox";
import { go } from "../App";

export default function NewJob({ health }: { health: Health | null }) {
  const [url, setUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [cookies, setCookies] = useState<File | null>(null);
  const [mode, setMode] = useState<"fast" | "full">("full");
  const [inpaint, setInpaint] = useState(false);
  const [browser, setBrowser] = useState("firefox");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const [drag, setDrag] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const gpu = health?.has_gpu ?? false;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    if (!url.trim() && !file) {
      setErr({ code: "no_input", message: "Paste a reel URL or drop a video file.", fix: "" });
      return;
    }
    const fd = new FormData();
    if (file) fd.append("file", file);
    else fd.append("url", url.trim());
    fd.append("mode", mode);
    fd.append("inpaint", String(inpaint));
    if (!file && browser) fd.append("browser", browser);
    if (!file && cookies) fd.append("cookies", cookies);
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

      <label className="block space-y-1">
        <span className="text-neutral-400">Instagram reel URL</span>
        <input
          data-testid="url-input"
          className="w-full rounded border border-neutral-800 bg-neutral-900 px-3 py-2 outline-none focus:border-neutral-600 disabled:opacity-40"
          placeholder="https://www.instagram.com/reel/…"
          value={url}
          disabled={!!file}
          onChange={(e) => setUrl(e.target.value)}
        />
      </label>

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
        className={`cursor-pointer rounded border border-dashed px-3 py-6 text-center ${drag ? "border-sky-500 bg-sky-950/30" : "border-neutral-700 hover:border-neutral-500"}`}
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
          <span className="text-neutral-500">…or drop a video file here / click to choose</span>
        )}
        <input
          ref={fileInput}
          data-testid="file-input"
          type="file"
          accept="video/*"
          className="hidden"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        />
      </div>

      <fieldset className="grid grid-cols-2 gap-4 rounded border border-neutral-800 p-3">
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
          <div className="text-neutral-400">Inpaint captions</div>
          <label
            className={`flex items-center gap-1.5 ${gpu ? "" : "opacity-40"}`}
            title={gpu ? "ProPainter: removes OCR captions into media/clean.mp4 (non-commercial licence)" : "Needs a CUDA GPU — none detected"}
          >
            <input type="checkbox" data-testid="inpaint" disabled={!gpu} checked={inpaint} onChange={(e) => setInpaint(e.target.checked)} />
            ProPainter → clean.mp4
          </label>
          <div className="text-xs text-neutral-500">{gpu ? "Slow; non-commercial licence" : "Disabled: no GPU"}</div>
        </div>
        <div className="space-y-1">
          <div className="text-neutral-400">Read cookies from</div>
          <select
            className="w-full rounded border border-neutral-800 bg-neutral-900 px-2 py-1.5 disabled:opacity-40"
            value={browser}
            disabled={!!file || !!cookies}
            onChange={(e) => setBrowser(e.target.value)}
          >
            <option value="">(none)</option>
            {(health?.browsers ?? ["firefox", "chrome", "edge"]).map((b) => (
              <option key={b} value={b}>
                {b}
              </option>
            ))}
          </select>
          <div className="text-xs text-neutral-500">Chrome/Edge are often unreadable on Windows; Firefox works best.</div>
        </div>
        <div className="space-y-1">
          <div className="text-neutral-400">…or cookies.txt</div>
          <input
            type="file"
            accept=".txt"
            disabled={!!file}
            className="w-full text-xs text-neutral-400 file:mr-2 file:rounded file:border-0 file:bg-neutral-800 file:px-2 file:py-1 file:text-neutral-200"
            onChange={(e) => setCookies(e.target.files?.[0] ?? null)}
          />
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
