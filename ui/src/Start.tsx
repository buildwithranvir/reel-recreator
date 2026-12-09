import { useRef, useState } from "react";
import {
  api,
  DEFAULT_ENGINE,
  engineUrl,
  netError,
  REPO_URL,
  setEngineUrl,
  type ApiErrorBody,
  type Job,
} from "./api";
import { go } from "./App";
import Problem from "./components/Problem";
import Top from "./components/Top";

const isVideo = (f: File) =>
  f.type.startsWith("video/") || /\.(mp4|mov|m4v|mkv|webm|avi)$/i.test(f.name);
const STEPS = [
  "Drop a reel",
  "It gets separated",
  "Add the clips it asks for",
  "Get your edit, and tell it what to change",
];

const stateOf = (j: Job) => {
  if (j.kind !== "remake") return "Not edited yet";
  if (j.status === "running" || j.status === "queued")
    return j.phase === "study" ? "Being separated…" : "Being edited…";
  if (j.status === "failed") return "Stopped by a problem";
  if (j.status === "cancelled") return "Stopped";
  return j.phase === "study" ? "Waiting for clips" : "Edited";
};

/** Step one: drop the reel. */
export default function Start({
  up,
  jobs,
  onJobs,
}: {
  up: boolean;
  jobs: Job[];
  onJobs: () => void;
}) {
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const input = useRef<HTMLInputElement>(null);

  async function take(f: File | undefined) {
    if (!f || busy) return;
    if (!isVideo(f))
      return setErr({
        code: "",
        message: `${f.name} is not a video.`,
        fix: "Choose an .mp4 or .mov file.",
      });
    setErr(null);
    setBusy(true);
    const fd = new FormData();
    fd.append("file", f);
    fd.append("name", f.name.replace(/\.[^.]+$/, ""));
    try {
      go(`/project/${(await api.remake(fd)).id}`);
    } catch (e) {
      setErr(netError(e));
      setBusy(false);
    }
  }
  const [link, setLink] = useState("");
  async function fromLink() {
    if (busy || !link.trim()) return;
    setErr(null);
    setBusy(true);
    const fd = new FormData();
    fd.append("url", link.trim());
    try {
      go(`/project/${(await api.remake(fd)).id}`);
    } catch (e) {
      setErr(netError(e));
      setBusy(false);
    }
  }
  // a reel that was only taken apart before becomes one that can be edited
  const open = (j: Job) =>
    (j.kind === "remake" ? Promise.resolve({ id: j.id }) : api.adopt(j.id))
      .then((x) => go(`/project/${x.id}`))
      .catch((e) => setErr(netError(e)));

  async function remove(j: Job) {
    if (!confirm(`Delete “${j.title || "this project"}” and its files?`))
      return;
    try {
      await api.remove(j.id);
      onJobs();
    } catch (e) {
      setErr(netError(e));
    }
  }

  return (
    <div
      className={`flex min-h-full flex-col ${jobs.length ? "" : "bg-blue"}`}
      onDragOver={(e) => {
        e.preventDefault();
        if (up) setDrag(true);
      }}
      onDragLeave={(e) =>
        !e.currentTarget.contains(e.relatedTarget as Node) && setDrag(false)
      }
      onDrop={(e) => {
        e.preventDefault();
        setDrag(false);
        if (up) take(e.dataTransfer.files?.[0]);
      }}
    >
      <div className="bg-blue text-white">
        <Top tone="dark" at="recreate" />
        <Problem error={err} onClose={() => setErr(null)} />
        <main className="grid items-center gap-x-14 gap-y-10 px-5 pb-12 pt-4 lg:min-h-[calc(100vh-150px)] lg:grid-cols-[minmax(0,1fr)_minmax(0,560px)] lg:px-10">
          <div>
            <h1 className="display text-[clamp(48px,7.4vw,108px)]">
              Any reel.
              <br />
              Your clips.
            </h1>
            <ol className="mt-8 space-y-2.5 text-[18px]">
              {STEPS.map((s, i) => (
                <li key={s} className="flex items-center gap-3">
                  <span
                    className={`grid h-8 w-8 shrink-0 place-items-center rounded-full text-[15px] font-semibold tabular-nums ${i ? "bg-white/20" : "bg-sun text-ink"}`}
                  >
                    {i + 1}
                  </span>
                  {s}
                </li>
              ))}
            </ol>
          </div>
          {up ? (
            <div>
              <button
                type="button"
                data-testid="reel-drop"
                disabled={busy}
                onClick={() => input.current?.click()}
                className={`flex h-[min(56vh,480px)] min-h-[300px] w-full flex-col items-center justify-center rounded-[36px] text-ink transition-colors ${drag ? "bg-white" : "bg-sun hover:bg-white"}`}
              >
                <svg
                  viewBox="0 0 64 64"
                  className="h-24 w-24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden
                >
                  <path d="M32 8v32M19 28l13 13 13-13M10 46v6a5 5 0 0 0 5 5h34a5 5 0 0 0 5-5v-6" />
                </svg>
                <span className="display mt-6 text-[clamp(30px,3.4vw,46px)]">
                  {busy
                    ? "Adding it…"
                    : drag
                      ? "Let go"
                      : "Drop your reel here"}
                </span>
                <span className="mt-2 text-[18px]">
                  {busy ? "One moment" : "or click to choose a video"}
                </span>
              </button>
              <form
                className="mt-3 flex gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  fromLink();
                }}
              >
                <input
                  data-testid="reel-link"
                  aria-label="Link to a reel"
                  spellCheck={false}
                  className="h-12 min-w-0 flex-1 rounded-full bg-white/15 px-5 text-[16px] text-white placeholder:text-white/70 focus:bg-white focus:text-ink"
                  placeholder="or paste a link to a reel"
                  value={link}
                  onChange={(e) => setLink(e.target.value)}
                />
                <button
                  type="submit"
                  className="btn-main h-12 shrink-0 bg-sun text-ink hover:bg-white"
                  disabled={busy || !link.trim()}
                >
                  {busy && link ? "Getting it…" : "Go"}
                </button>
              </form>
            </div>
          ) : (
            <Offline />
          )}
          <input
            ref={input}
            data-testid="reel-input"
            type="file"
            accept="video/*"
            className="hidden"
            aria-label="Choose a reel"
            onChange={(e) => take(e.target.files?.[0])}
          />
        </main>
      </div>

      {jobs.length > 0 && (
        <section className="px-5 py-10 lg:px-10">
          <h2 className="display text-[34px]">Your reels</h2>
          <ul className="mt-5 grid grid-cols-2 gap-x-5 gap-y-7 md:grid-cols-3 xl:grid-cols-5">
            {jobs.map((j) => (
              <li key={j.id} data-testid="project" className="min-w-0">
                <button
                  type="button"
                  className="group block w-full text-left"
                  onClick={() => open(j)}
                >
                  <span className="block aspect-video overflow-hidden rounded-2xl bg-ink">
                    {j.has_thumb && (
                      <img
                        src={`${api.fileUrl(j.id, "thumb")}?v=${j.finished ?? 0}`}
                        alt=""
                        width={320}
                        height={180}
                        loading="lazy"
                        className="h-full w-full object-cover group-hover:opacity-85"
                      />
                    )}
                  </span>
                  <span className="mt-2 block truncate font-semibold">
                    {j.title || "Reel"}
                  </span>
                </button>
                <div className="flex justify-between gap-3 text-[15px] text-soft">
                  <span className="truncate">{stateOf(j)}</span>
                  {j.status !== "running" && (
                    <button
                      type="button"
                      className="hover:text-now"
                      aria-label={`Delete ${j.title || "project"}`}
                      onClick={() => remove(j)}
                    >
                      Delete
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

/** The web page, when Reel Recreator is not running on this computer. */
function Offline() {
  const [url, setUrl] = useState(engineUrl() || DEFAULT_ENGINE);
  return (
    <div data-testid="connect" className="rounded-[36px] bg-white p-8 text-ink">
      <h2 className="display text-[34px]">First, open it on your computer</h2>
      <p className="mt-4 text-[17px]">
        Double-click the Reel Recreator icon on your desktop. This page connects
        by itself.
      </p>
      <p className="mt-3 text-soft">
        If your browser asks to access your local network, choose Allow.
      </p>
      {REPO_URL && (
        <p className="mt-3">
          Don’t have it yet?{" "}
          <a className="link" href={REPO_URL} target="_blank" rel="noreferrer">
            Install it
          </a>
        </p>
      )}
      <details className="mt-5 text-[15px] text-soft">
        <summary>Trouble connecting?</summary>
        <p className="mt-2">
          Use Chrome, Edge or Firefox. If you changed its address, enter it
          here.
        </p>
        <div className="mt-2 flex gap-2">
          <input
            aria-label="Address"
            data-testid="engine-url"
            spellCheck={false}
            className="field"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
          <button
            type="button"
            className="btn h-auto"
            onClick={() => setEngineUrl(url)}
          >
            Save
          </button>
        </div>
      </details>
    </div>
  );
}
