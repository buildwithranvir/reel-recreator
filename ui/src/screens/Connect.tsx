import { useState } from "react";
import { DEFAULT_ENGINE, REPO_URL, engineUrl, setEngineUrl } from "../api";
import HowItWorks from "../components/HowItWorks";
import { Dot } from "../components/Logo";

/** The web app's front page, until it reaches ReelForge on this computer. */
export default function Connect({ checking, onRetry }: { checking: boolean; onRetry: () => void }) {
  const [url, setUrl] = useState(engineUrl() || DEFAULT_ENGINE);
  const isSafari = /^((?!chrome|android).)*safari/i.test(navigator.userAgent);

  return (
    <div className="px-5 pb-20 pt-12 lg:px-12 lg:pt-16" data-testid="connect">
      <div className="grid items-start gap-x-16 gap-y-10 lg:grid-cols-[1fr_440px]">
        <div>
          <h1 className="poster text-[clamp(48px,7.4vw,108px)]">
            Recreate any reel
            <br />
            with your clips
          </h1>
          <p className="mt-6 max-w-[50ch] text-[18px] leading-snug text-neutral-200">
            ReelForge studies a reel, tells you what to film, and edits your clips the same way. It runs on your own computer, so your videos never leave it.
          </p>
        </div>

        <div className="bg-film p-6">
          <h2 className="flex items-center gap-2.5 text-[18px] font-semibold text-white">
            <Dot tone={checking ? "busy" : "warn"} />
            Start ReelForge to continue
          </h2>
          <ol className="mt-4 space-y-3 text-[15px] leading-snug text-neutral-200">
            <li>
              <b className="text-white">Open it.</b> Double-click the ReelForge icon on your desktop. This page connects by itself.
            </li>
            <li>
              <b className="text-white">Say yes.</b> If the browser asks to reach your local network, allow it. That is ReelForge on your computer.
            </li>
            <li>
              <b className="text-white">New here?</b>{" "}
              {REPO_URL ? (
                <a className="underline underline-offset-4 hover:text-white" href={REPO_URL} target="_blank" rel="noreferrer">
                  Get ReelForge on GitHub
                </a>
              ) : (
                "Install ReelForge"
              )}{" "}
              and run <code className="bg-neutral-900 px-1.5 py-0.5 font-mono text-[13px]">setup.ps1</code>. It needs a Windows PC, ideally with an NVIDIA graphics card.
            </li>
          </ol>
          <button type="button" data-testid="retry" onClick={onRetry} className="btn-primary mt-5">
            Connect
          </button>
          {isSafari && <p className="mt-4 text-[14px] text-ember-300">Safari blocks this. Use Chrome, Edge or Firefox.</p>}
          <details className="mt-5 text-[14px] text-neutral-300">
            <summary className="cursor-pointer">Engine address (advanced)</summary>
            <div className="mt-3 flex gap-2">
              <input aria-label="Engine address" data-testid="engine-url" className="field font-mono text-[13px]" value={url} onChange={(e) => setUrl(e.target.value)} />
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
          </details>
        </div>
      </div>

      <div className="film mt-16 -mx-5 lg:-mx-12" aria-hidden>
        <div className="flex gap-1.5 overflow-hidden px-1.5">
          {[3, 1, 2, 5, 1, 1, 4, 2, 1, 3, 2].map((w, i) => (
            <div key={i} className={`h-[110px] rounded-[3px] ${i === 3 ? "bg-go" : "bg-neutral-800"}`} style={{ flex: w }} />
          ))}
        </div>
      </div>

      <div className="mt-14">
        <HowItWorks />
      </div>
    </div>
  );
}
