import { useRef, useState } from "react";
import { api, ApiError, type ApiErrorBody, type Health } from "../api";
import ErrorBox from "../components/ErrorBox";
import { go } from "../App";

export default function NewJob({ health }: { health: Health | null }) {
  const [path, setPath] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<"fast" | "full">("full");
  const [inpaint, setInpaint] = useState<"auto" | "on" | "off">("auto");
  const [textLayers, setTextLayers] = useState(true);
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
    fd.append("inpaint", textLayers || inpaint !== "auto" ? inpaint : "off");
    fd.append("text_layers", String(textLayers));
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

  const target = health?.filmcraft ? "FilmCraft" : "Premiere Pro";

  return (
    <form onSubmit={submit} className="mx-auto max-w-3xl space-y-6 px-6 py-10">
      <div className="space-y-3">
        <div className="eyebrow">Reel → editable timeline · runs on this computer</div>
        <h1 className="text-3xl font-semibold leading-tight tracking-tight text-white">
          Drop a reel. Get the <span className="text-ember-400">{target}</span> project back.
        </h1>
        <p className="max-w-2xl text-[14px] leading-relaxed text-neutral-400">
          ReelForge splits the video at every cut, rebuilds the on-screen text as editable text layers in the same
          font and style, with every keyframe, cuts out stickers and masked insets, separates music and vocals,
          finds the beats and transcribes the speech. Every layer comes with a confidence score.
        </p>
      </div>

      <ol className="grid grid-cols-3 gap-3 text-xs">
        {[
          ["1", "Drop the video", "Your downloaded .mp4 / .mov"],
          ["2", "Analyse locally", "GPU models, nothing uploaded"],
          ["3", "Open the project", health?.filmcraft ? "timeline.fcproj in FilmCraft" : "timeline.xml in Premiere"],
        ].map(([n, t, d]) => (
          <li key={n} className="card flex items-start gap-3 px-3.5 py-3">
            <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-ember-500/15 text-[11px] font-bold text-ember-300">
              {n}
            </span>
            <span>
              <span className="block font-medium text-neutral-100">{t}</span>
              <span className="text-neutral-500">{d}</span>
            </span>
          </li>
        ))}
      </ol>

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
        className={`group cursor-pointer rounded-2xl border-2 border-dashed px-6 py-12 text-center transition-all ${
          drag
            ? "scale-[1.01] border-ember-400 bg-ember-500/10"
            : file
              ? "border-emerald-500/50 bg-emerald-500/5"
              : "border-neutral-700 bg-neutral-900/40 hover:border-ember-500/60 hover:bg-neutral-900/70"
        }`}
      >
        <svg viewBox="0 0 24 24" className={`mx-auto mb-3 h-10 w-10 ${file ? "text-emerald-400" : "text-neutral-500 group-hover:text-ember-400"}`} fill="none" stroke="currentColor" strokeWidth="1.5">
          {file ? (
            <path strokeLinecap="round" strokeLinejoin="round" d="M9 12.75 11.25 15 15 9.75M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z" />
          ) : (
            <path strokeLinecap="round" strokeLinejoin="round" d="m15.75 10.5 4.72-4.72a.75.75 0 0 1 1.28.53v11.38a.75.75 0 0 1-1.28.53l-4.72-4.72M4.5 18.75h9a2.25 2.25 0 0 0 2.25-2.25v-9a2.25 2.25 0 0 0-2.25-2.25h-9A2.25 2.25 0 0 0 2.25 7.5v9a2.25 2.25 0 0 0 2.25 2.25Z" />
          )}
        </svg>
        {file ? (
          <span className="text-[14px]">
            <span className="font-medium text-white">{file.name}</span>
            <span className="text-neutral-500"> · {(file.size / 1e6).toFixed(1)} MB</span>
            <button
              type="button"
              className="ml-3 text-xs text-neutral-400 underline hover:text-white"
              onClick={(e) => {
                e.stopPropagation();
                setFile(null);
              }}
            >
              remove
            </button>
          </span>
        ) : (
          <span className="text-[14px] text-neutral-300">
            Drop your downloaded reel here, or <span className="text-ember-400 underline-offset-2 group-hover:underline">browse</span>
            <span className="mt-1 block text-xs text-neutral-500">.mp4 · .mov · .m4v · .mkv · .webm</span>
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

      <label className="block space-y-1.5">
        <span className="text-neutral-400">…or paste the video's path on this computer</span>
        <input
          data-testid="path-input"
          className="field font-mono text-[12px]"
          placeholder="C:\Users\you\Downloads\reel.mp4"
          value={path}
          disabled={!!file}
          onChange={(e) => setPath(e.target.value)}
        />
        <span className="text-xs text-neutral-500">Uses the file in place, without copying it through the browser. Explorer's "Copy as path" works.</span>
      </label>

      <fieldset className="card divide-y divide-neutral-800/80">
        <Option
          title="Editable text layers"
          desc="Recognise every caption's font, colour, outline, shadow and box, and rebuild it as a text layer with its animation keyframes. Also finds stickers, masked insets, freezes and flashes."
        >
          <Toggle testid="text-layers" on={textLayers} onChange={setTextLayers} />
        </Option>
        <Option
          title="Remove the original text"
          desc={
            gpu
              ? "Paints the burned-in text and stickers out of the footage (ProPainter, GPU, non-commercial licence) so the rebuilt layers can be moved and edited. Takes a few minutes per reel. Auto = in full mode, when layers were rebuilt."
              : "Needs a CUDA GPU (none detected): the rebuilt layers sit on top of the original text."
          }
        >
          <Segmented
            name="inpaint"
            value={gpu ? inpaint : "off"}
            disabled={!gpu}
            options={[
              ["auto", "Auto"],
              ["on", "On"],
              ["off", "Off"],
            ]}
            onChange={(v) => setInpaint(v as "auto" | "on" | "off")}
          />
        </Option>
        <Option
          title="Quality"
          desc={mode === "fast" ? "Whisper turbo, OCR 2 fps, no zoom/pan tracking. About half the time." : "Whisper large-v3, OCR 5 fps, zoom/pan tracked on every frame. Best result."}
        >
          <div className="grid grid-cols-2 gap-1 rounded-lg bg-neutral-950/70 p-1">
            {(["fast", "full"] as const).map((m) => (
              <label
                key={m}
                className={`relative flex cursor-pointer items-center justify-center gap-1.5 rounded-md px-3 py-1 capitalize transition-colors ${
                  mode === m ? "bg-neutral-800 text-white" : "text-neutral-400 hover:text-neutral-200"
                }`}
              >
                <input type="radio" name="mode" className="absolute inset-0 z-10 m-0 h-full w-full cursor-pointer appearance-none opacity-0 disabled:cursor-not-allowed" data-testid={`mode-${m}`} checked={mode === m} onChange={() => setMode(m)} />
                {m}
              </label>
            ))}
          </div>
        </Option>
        <Option title="Apply zoom / pan to the shots" desc="Zoom, pan and rotation are always measured and marked; this also keyframes them onto V1 (experimental).">
          <Toggle testid="apply-motion" on={applyMotion} onChange={setApplyMotion} />
        </Option>
      </fieldset>

      <ErrorBox error={err} />

      <div className="flex items-center gap-4">
        <button type="submit" data-testid="submit" disabled={busy} className="btn-primary px-6 py-2.5 text-[14px]">
          {busy ? "Starting…" : "Start"}
          {!busy && <span aria-hidden>→</span>}
        </button>
        <span className="text-xs text-neutral-500">Videos and results stay on this computer.</span>
      </div>
    </form>
  );
}

function Option({ title, desc, children }: { title: string; desc: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center gap-4 px-4 py-3.5">
      <div className="min-w-0 flex-1">
        <div className="font-medium text-neutral-100">{title}</div>
        <div className="mt-0.5 text-xs leading-relaxed text-neutral-500">{desc}</div>
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  );
}

function Toggle({ on, onChange, testid }: { on: boolean; onChange: (v: boolean) => void; testid: string }) {
  return (
    <label className="relative inline-flex cursor-pointer items-center">
      <input type="checkbox" className="peer absolute inset-0 z-10 m-0 h-full w-full cursor-pointer appearance-none opacity-0 disabled:cursor-not-allowed" data-testid={testid} checked={on} onChange={(e) => onChange(e.target.checked)} />
      <span className="h-5 w-9 rounded-full bg-neutral-700 transition-colors peer-checked:bg-ember-500 peer-focus-visible:ring-2 peer-focus-visible:ring-ember-400/50" />
      <span className="absolute left-0.5 top-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform peer-checked:translate-x-4" />
    </label>
  );
}

function Segmented({
  name,
  value,
  options,
  onChange,
  disabled,
}: {
  name: string;
  value: string;
  options: [string, string][];
  onChange: (v: string) => void;
  disabled?: boolean;
}) {
  return (
    <div className={`grid grid-flow-col gap-1 rounded-lg bg-neutral-950/70 p-1 ${disabled ? "opacity-40" : ""}`}>
      {options.map(([v, label]) => (
        <label
          key={v}
          className={`relative flex items-center justify-center rounded-md px-3 py-1 transition-colors ${disabled ? "cursor-not-allowed" : "cursor-pointer"} ${
            value === v ? "bg-neutral-800 text-white" : "text-neutral-400 hover:text-neutral-200"
          }`}
        >
          <input type="radio" name={name} className="absolute inset-0 z-10 m-0 h-full w-full cursor-pointer appearance-none opacity-0 disabled:cursor-not-allowed" data-testid={`${name}-${v}`} disabled={disabled} checked={value === v} onChange={() => onChange(v)} />
          {label}
        </label>
      ))}
    </div>
  );
}
