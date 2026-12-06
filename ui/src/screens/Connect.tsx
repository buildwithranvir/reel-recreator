import { useState } from "react";
import { DEFAULT_ENGINE, REPO_URL, engineUrl, setEngineUrl } from "../api";

// Shown by the hosted web app while it cannot reach the ReelForge engine on this computer.
export default function Connect({ checking, onRetry }: { checking: boolean; onRetry: () => void }) {
  const [url, setUrl] = useState(engineUrl() || DEFAULT_ENGINE);
  const isSafari = /^((?!chrome|android).)*safari/i.test(navigator.userAgent);

  const engine = engineUrl() || DEFAULT_ENGINE;
  const code = "rounded bg-neutral-800 px-1.5 py-0.5 font-mono text-[12px] text-neutral-100";

  return (
    <div className="mx-auto max-w-4xl space-y-8 px-6 py-12" data-testid="connect">
      <div className="space-y-4">
        <div className="eyebrow">Open-source · local-first · GPU</div>
        <h1 className="max-w-3xl text-4xl font-semibold leading-[1.1] tracking-tight text-white">
          Turn a downloaded reel into an <span className="text-ember-400">editable timeline</span>.
        </h1>
        <p className="max-w-2xl text-[15px] leading-relaxed text-neutral-400">
          ReelForge splits the reel at its cuts, separates music and vocals, finds the beats, reads the on-screen
          captions and transcribes speech, then writes a project you open in FilmCraft or Adobe Premiere Pro. The
          analysis runs on your own computer. This page only talks to the ReelForge engine on your machine, so your
          videos never leave it.
        </p>
        <div className="flex flex-wrap gap-2 pt-1">
          {["Cuts + transitions", "Music / vocal stems", "Beat markers", "On-screen text (OCR)", "Speech transcript", "Confidence per layer"].map((f) => (
            <span key={f} className="chip">{f}</span>
          ))}
        </div>
      </div>

      <div className="card flex flex-wrap items-center gap-3 border-amber-700/40 bg-amber-950/20 p-4">
        <span className={`inline-block h-2.5 w-2.5 rounded-full ${checking ? "animate-pulse bg-amber-400" : "bg-amber-600"}`} />
        <div className="min-w-0 flex-1">
          <div className="font-medium text-amber-200">
            Waiting for the engine at <code className="font-mono text-amber-100">{engine}</code>
          </div>
          <div className="text-xs text-neutral-400">This page checks again every few seconds and connects on its own.</div>
        </div>
        <button type="button" data-testid="retry" onClick={onRetry} className="btn-primary">
          Check again now
        </button>
      </div>

      <ol className="grid gap-3 md:grid-cols-3">
        <li className="card space-y-2 p-4">
          <div className="eyebrow">Step 1 · first time only</div>
          <div className="font-medium text-white">Install ReelForge</div>
          <div className="text-neutral-400">
            On a Windows PC (NVIDIA GPU recommended), get the project
            {REPO_URL ? (
              <>
                {" "}from{" "}
                <a className="text-ember-300 hover:underline" href={REPO_URL} target="_blank" rel="noreferrer">
                  GitHub
                </a>
              </>
            ) : null}{" "}
            and run <code className={code}>setup.ps1</code>.
          </div>
        </li>
        <li className="card space-y-2 p-4">
          <div className="eyebrow">Step 2</div>
          <div className="font-medium text-white">Start the engine</div>
          <div className="text-neutral-400">
            Double-click <code className={code}>ReelForge UI.cmd</code> in the project folder and keep its window
            open.
          </div>
        </li>
        <li className="card space-y-2 p-4">
          <div className="eyebrow">Step 3</div>
          <div className="font-medium text-white">Allow the connection</div>
          <div className="text-neutral-400">
            If the browser asks whether this site may access devices on your local network, allow it: that is the
            engine on your own computer.
          </div>
        </li>
      </ol>

      {isSafari && (
        <div className="rounded-xl border border-red-800 bg-red-950/30 p-3 text-sm text-red-300">
          Safari blocks secure websites from reaching local apps. Use Chrome, Edge or Firefox, or open the local UI at{" "}
          <code>http://127.0.0.1:8765</code>.
        </div>
      )}

      <details className="card p-4 text-sm">
        <summary className="cursor-pointer text-neutral-400">Engine address (advanced)</summary>
        <div className="mt-3 flex gap-2">
          <input data-testid="engine-url" className="field font-mono text-[12px]" value={url} onChange={(e) => setUrl(e.target.value)} />
          <button
            type="button"
            className="btn shrink-0"
            onClick={() => {
              setEngineUrl(url);
              onRetry();
            }}
          >
            Save & retry
          </button>
        </div>
        <div className="mt-2 text-xs text-neutral-500">
          Default {DEFAULT_ENGINE}. Change it only if you started the engine with a different <code>--port</code>.
        </div>
      </details>
    </div>
  );
}
