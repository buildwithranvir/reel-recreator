import { useEffect, useState } from "react";
import { api, HOSTED, type MadeVideo, type VideoShape } from "../api";

export const time = (s: number | null) => (s == null ? "" : Math.round(s) < 60 ? `${Math.round(s)} s` : `${Math.floor(Math.round(s) / 60)} min ${Math.round(s) % 60} s`);
export const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
export const day = (s: number) => new Date(s * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
export const plain = (name: string) => name.replace(/\.[^.]+$/, "").replace(/^youtube-/, "YouTube ");
/** A long name is set smaller, so it does not fill the stage. */
export const big = (name: string, usual: string) => (name.length > 34 ? "text-[clamp(20px,1.9vw,27px)] leading-[1.08]" : usual);
export const SHAPES: Record<VideoShape, string> = { wide: "YouTube", tall: "Reels" };
export const hasFiles = (e: React.DragEvent) => e.dataTransfer.types.includes("Files");
export type Act = (p: Promise<unknown>) => void;

/** The time now, told every second. */
export function useNow(): number {
  const [n, set] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const i = window.setInterval(() => set(Date.now() / 1000), 1000);
    return () => window.clearInterval(i);
  }, []);
  return n;
}

export function Tick({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="m3 8.5 3.2 3.2L13 4.8" />
    </svg>
  );
}
export function Plus({ className = "h-9 w-9" }: { className?: string }) {
  return (
    <svg viewBox="0 0 48 48" className={className} fill="none" stroke="currentColor" strokeWidth="6" strokeLinecap="round" aria-hidden>
      <path d="M24 8v32M8 24h32" />
    </svg>
  );
}

/** One line that opens. Everything that is only sometimes interesting stands behind one. */
export function Fold({ title, n, children }: { title: string; n?: number; children: React.ReactNode }) {
  return (
    <details className="fold border-t-2 border-line first:border-t-0">
      <summary className="py-4 text-[18px]">{title}{n !== undefined && <span className="ml-2 font-normal tabular-nums text-soft">{n}</span>}</summary>
      <div className="pb-7 pt-2">{children}</div>
    </details>
  );
}

/** What was put away: still used, and one press brings it back. */
export function Away({ n, act, children }: { n: number; act: Act; children: React.ReactNode }) {
  return (
    <Fold title="Put away" n={n}>
      <p className="mb-5 max-w-[68ch] text-soft">Your videos still use everything that was learned from these. <button type="button" className="quiet" data-testid="bring-back" onClick={() => act(api.showAll())}>Show them again</button></p>
      {children}
    </Fold>
  );
}

/** Two or more words to choose one from. The white patch slides to the chosen one. */
export function Switch<T extends string>({ all, on, pick, label }: { all: readonly (readonly [T, string])[]; on: T; pick: (x: T) => void; label: string }) {
  const n = all.findIndex(([k]) => k === on);
  return (
    <div role="group" aria-label={label} className={`relative grid rounded-xl bg-white/12 p-1 ${all.length > 3 ? "grid-cols-2 sm:grid-cols-[repeat(var(--n),minmax(0,1fr))]" : "grid-cols-[repeat(var(--n),minmax(0,1fr))]"}`} style={{ "--n": all.length } as React.CSSProperties}>
      <span aria-hidden className={`absolute inset-y-1 left-1 rounded-lg bg-white transition-transform duration-200 ease-(--ease-out-strong) ${all.length > 3 ? "max-sm:hidden" : ""}`} style={{ width: `calc((100% - 8px) / ${all.length})`, transform: `translateX(${n * 100}%)` }} />
      {all.map(([k, name]) => (
        <button key={k} type="button" aria-pressed={k === on} onClick={() => pick(k)} className={`relative h-8 rounded-lg px-4 font-semibold transition-colors ${k === on ? `text-ink ${all.length > 3 ? "max-sm:bg-white" : ""}` : "hover:bg-white/10"}`}>
          {name}
        </button>
      ))}
    </div>
  );
}

// One picture out of each finished film, taken one at a time so that the film being watched never waits for them.
const shots = new Map<string, string>();
const waiting: (() => Promise<void>)[] = [];
let taking = false;
async function run() {
  if (taking) return;
  taking = true;
  for (let job = waiting.shift(); job; job = waiting.shift()) await job();
  taking = false;
}
function take(url: string, at: number): Promise<string> {
  return new Promise((ok, no) => {
    const f = document.createElement("video");
    const end = (go: () => void) => {
      window.clearTimeout(late);
      f.onerror = null;
      go();
      f.removeAttribute("src");
      f.load();
    };
    const late = window.setTimeout(() => end(() => no(new Error("late"))), 8000);
    f.muted = true;
    f.preload = "auto";
    if (HOSTED) f.crossOrigin = "anonymous";
    f.onloadedmetadata = () => (f.currentTime = at);
    f.onerror = () => end(() => no(new Error("film")));
    f.onseeked = () =>
      end(() => {
        try {
          const c = document.createElement("canvas");
          c.width = Math.min(960, f.videoWidth);
          c.height = Math.round((c.width / f.videoWidth) * f.videoHeight);
          c.getContext("2d")!.drawImage(f, 0, 0, c.width, c.height);
          ok(c.toDataURL("image/jpeg", 0.82));
        } catch (e) {
          no(e);
        }
      });
    f.src = url;
  });
}
/** A picture of a finished video in one shape; empty until there is one. */
export function useShot(v: MadeVideo, shape: VideoShape | undefined): string {
  const { id, file, seconds } = v;
  const key = shape ? `${id}/${shape}/${file}` : "";
  const [, seen] = useState("");
  useEffect(() => {
    if (!shape || shots.has(key)) return;
    let live = true;
    waiting.push(async () => {
      if (live && !shots.has(key)) shots.set(key, await take(api.videoUrl(id, shape, false, file), (seconds ?? 10) * 0.3).catch(() => api.videoFrame(id, 0, 1)));
      if (live) seen(key);
    });
    run();
    return () => {
      live = false;
    };
  }, [key, shape, id, file, seconds]);
  return shots.get(key) ?? "";
}
