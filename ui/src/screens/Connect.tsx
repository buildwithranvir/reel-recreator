import { useState } from "react";
import { DEFAULT_ENGINE, REPO_URL, engineUrl, setEngineUrl } from "../api";

// Shown by the hosted web app while it cannot reach the ReelForge engine on this computer.
export default function Connect({ checking, onRetry }: { checking: boolean; onRetry: () => void }) {
  const [url, setUrl] = useState(engineUrl() || DEFAULT_ENGINE);
  const isSafari = /^((?!chrome|android).)*safari/i.test(navigator.userAgent);

  return (
    <div className="mx-auto max-w-2xl space-y-6 p-6" data-testid="connect">
      <div className="space-y-2">
        <h1 className="text-xl font-semibold text-white">Turn a downloaded reel into a Premiere Pro sequence</h1>
        <p className="text-neutral-400">
          ReelForge splits the reel at its cuts, separates music and vocals, finds the beats, reads the on-screen
          captions and transcribes speech, then writes a timeline you open in Adobe Premiere Pro. The analysis runs on
          your own computer, with your GPU. Your videos never leave your machine: this page only talks to the
          ReelForge engine on your computer.
        </p>
      </div>

      <div className="rounded border border-amber-700/60 bg-amber-950/30 p-4">
        <div className="flex items-center gap-2 font-medium text-amber-300">
          <span className={`inline-block h-2 w-2 rounded-full ${checking ? "animate-pulse bg-amber-400" : "bg-amber-600"}`} />
          Not connected to the engine at <code className="text-amber-200">{engineUrl() || DEFAULT_ENGINE}</code>
        </div>
        <div className="mt-1 text-sm text-neutral-400">This page checks again every few seconds.</div>
      </div>

      <ol className="list-decimal space-y-3 pl-5 text-neutral-300">
        <li>
          <span className="font-medium text-white">First time only: install ReelForge</span> on a Windows PC (NVIDIA
          GPU recommended): download the project
          {REPO_URL ? (
            <>
              {" "}
              from{" "}
              <a className="text-sky-400 hover:underline" href={REPO_URL} target="_blank" rel="noreferrer">
                GitHub
              </a>
            </>
          ) : null}{" "}
          and run <code className="text-neutral-200">setup.ps1</code>.
        </li>
        <li>
          <span className="font-medium text-white">Start the engine:</span> double-click{" "}
          <code className="text-neutral-200">ReelForge UI.cmd</code> in the project folder (or run{" "}
          <code className="text-neutral-200">uv run reelforge ui --no-browser</code>). Keep that window open.
        </li>
        <li>
          <span className="font-medium text-white">Allow the connection</span> if your browser asks whether this site
          may access devices on your local network: that is the engine on your own computer.
        </li>
      </ol>

      {isSafari && (
        <div className="rounded border border-red-800 bg-red-950/30 p-3 text-sm text-red-300">
          Safari blocks secure websites from reaching local apps. Use Chrome, Edge or Firefox, or open the local UI at{" "}
          <code>http://127.0.0.1:8765</code>.
        </div>
      )}

      <details className="rounded border border-neutral-800 p-3 text-sm">
        <summary className="cursor-pointer text-neutral-400">Engine address (advanced)</summary>
        <div className="mt-3 flex gap-2">
          <input
            data-testid="engine-url"
            className="flex-1 rounded border border-neutral-800 bg-neutral-900 px-3 py-1.5 outline-none focus:border-neutral-600"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
          <button
            type="button"
            className="rounded bg-neutral-800 px-3 py-1.5 hover:bg-neutral-700"
            onClick={() => {
              setEngineUrl(url);
              onRetry();
            }}
          >
            Save & retry
          </button>
        </div>
        <div className="mt-2 text-neutral-500">
          Default {DEFAULT_ENGINE}. Change it only if you started the engine with a different <code>--port</code>.
        </div>
      </details>

      <button
        type="button"
        data-testid="retry"
        onClick={onRetry}
        className="rounded bg-sky-600 px-4 py-2 font-medium text-white hover:bg-sky-500"
      >
        Check again now
      </button>
    </div>
  );
}
