import { useEffect, useState } from "react";
import { api, HOSTED, type Health } from "./api";
import Connect from "./screens/Connect";
import NewJob from "./screens/NewJob";
import JobView from "./screens/JobView";
import History from "./screens/History";
import ReviewScreen from "./screens/Review";

type Route = { name: "new" } | { name: "history" } | { name: "job"; id: string } | { name: "review"; id: string };

function parse(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/");
  if (parts[0] === "job" && parts[1]) return { name: "job", id: parts[1] };
  if (parts[0] === "review" && parts[1]) return { name: "review", id: parts[1] };
  if (parts[0] === "history") return { name: "history" };
  return { name: "new" };
}

export function go(path: string) {
  window.location.hash = path;
}

export default function App() {
  const [route, setRoute] = useState<Route>(() => parse(window.location.hash));
  const [health, setHealth] = useState<Health | null>(null);
  const [engineDown, setEngineDown] = useState(false);
  const [checking, setChecking] = useState(true);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const on = () => setRoute(parse(window.location.hash));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  // Health check. The hosted web app keeps polling, so it connects as soon as the local engine starts and notices
  // if the engine stops.
  useEffect(() => {
    let alive = true;
    const check = () => {
      setChecking(true);
      api
        .health()
        .then((h) => alive && (setHealth(h), setEngineDown(false)))
        .catch(() => alive && (setHealth(null), setEngineDown(true)))
        .finally(() => alive && setChecking(false));
    };
    check();
    const t = HOSTED ? window.setInterval(check, engineDown ? 3000 : 15000) : undefined;
    return () => {
      alive = false;
      if (t) window.clearInterval(t);
    };
  }, [tick, engineDown]);

  const tab = (name: string, label: string, href: string) => (
    <a
      href={href}
      className={`px-3 py-1.5 rounded ${route.name === name ? "bg-neutral-800 text-white" : "text-neutral-400 hover:text-white"}`}
    >
      {label}
    </a>
  );

  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center gap-4 border-b border-neutral-800 px-4 py-2">
        <span className="font-semibold tracking-tight text-white">ReelForge</span>
        <nav className="flex gap-1">
          {tab("new", "New job", "#/new")}
          {tab("history", "History", "#/history")}
        </nav>
        <div className="ml-auto flex gap-3 text-xs text-neutral-500">
          {HOSTED && (
            <span data-testid="engine-status" className={engineDown ? "text-amber-500" : "text-emerald-500"}>
              {engineDown ? "● engine offline" : health ? "● engine connected" : "● connecting…"}
            </span>
          )}
          {health && (
            <>
              <span data-testid="device">
                {health.device.kind.toUpperCase()} · {health.device.name}
                {health.device.vram_gb ? ` · ${health.device.vram_gb} GB` : ""}
              </span>
              <span>
                Premiere: {health.premiere.length ? health.premiere.join(", ") : <span className="text-amber-500">not found</span>}
              </span>
              <span>v{health.version}</span>
            </>
          )}
        </div>
      </header>
      <main className="min-h-0 flex-1 overflow-auto">
        {HOSTED && !health ? (
          <Connect checking={checking} onRetry={() => setTick((n) => n + 1)} />
        ) : (
          <>
        {route.name === "new" && <NewJob health={health} />}
        {route.name === "history" && <History />}
        {route.name === "job" && <JobView id={route.id} health={health} />}
        {route.name === "review" && <ReviewScreen id={route.id} />}
          </>
        )}
      </main>
    </div>
  );
}
