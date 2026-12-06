import { useEffect, useState } from "react";
import { api, HOSTED, type Health } from "./api";
import Connect from "./screens/Connect";
import NewJob from "./screens/NewJob";
import JobView from "./screens/JobView";
import History from "./screens/History";
import ReviewScreen from "./screens/Review";
import Logo, { Dot } from "./components/Logo";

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

  const nav = (name: string, label: string, href: string, icon: React.ReactNode) => (
    <a
      href={href}
      className={`flex items-center gap-2.5 rounded-lg px-2.5 py-2 font-medium transition-colors ${
        route.name === name || (name === "history" && (route.name === "job" || route.name === "review"))
          ? "bg-neutral-800/80 text-white shadow-[inset_0_0_0_1px_rgb(255_255_255/0.04)]"
          : "text-neutral-400 hover:bg-neutral-900 hover:text-white"
      }`}
    >
      <svg viewBox="0 0 24 24" className="h-4 w-4 shrink-0" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        {icon}
      </svg>
      <span className="lg:inline">{label}</span>
    </a>
  );

  const status = (
    <div className="space-y-1.5 text-xs">
      {HOSTED && (
        <div data-testid="engine-status" className="flex items-center gap-2 text-neutral-400">
          <Dot tone={engineDown ? "warn" : health ? "ok" : "busy"} />
          {engineDown ? "Engine offline" : health ? "Engine connected" : "Connecting…"}
        </div>
      )}
      {health && (
        <>
          <div data-testid="device" className="flex items-center gap-2 text-neutral-400" title="Where the analysis runs">
            <Dot tone={health.has_gpu ? "ok" : "warn"} />
            <span className="truncate">
              {health.device.kind.toUpperCase()} · {health.device.name}
              {health.device.vram_gb ? ` · ${health.device.vram_gb} GB` : ""}
            </span>
          </div>
          <div className="flex items-center gap-2 text-neutral-400" title="FilmCraft: writes a native .fcproj project">
            <Dot tone={health.filmcraft ? "ok" : "off"} />
            <span className="truncate">{health.filmcraft ? health.filmcraft : "FilmCraft not found"}</span>
          </div>
          <div className="flex items-center gap-2 text-neutral-400" title="Adobe Premiere Pro (imports exports/timeline.xml)">
            <Dot tone={health.premiere.length ? "ok" : "off"} />
            <span className="truncate">{health.premiere.length ? health.premiere.join(", ") : "Premiere: XML export"}</span>
          </div>
        </>
      )}
    </div>
  );

  return (
    <div className="flex h-full flex-col lg:flex-row">
      <aside className="flex shrink-0 flex-col gap-4 border-b border-neutral-800/80 bg-neutral-950/80 px-4 py-3 backdrop-blur-md lg:w-60 lg:border-b-0 lg:border-r lg:py-5">
        <div className="flex items-center gap-4 lg:block">
          <a href="#/new" className="flex items-center gap-2.5 lg:mb-6 lg:px-1">
            <Logo />
            <span className="text-[15px] font-semibold tracking-tight text-white">
              Reel<span className="text-ember-400">Forge</span>
            </span>
          </a>
          <nav className="flex gap-1 lg:flex-col">
            {nav("new", "New job", "#/new", <path d="M12 5v14M5 12h14" />)}
            {nav("history", "Projects", "#/history", <path d="M3 7.5h18M3 12h18M3 16.5h12" />)}
          </nav>
          <div className="ml-auto lg:hidden">{health && <span className="text-xs text-neutral-600">v{health.version}</span>}</div>
        </div>
        <div className="lg:mt-auto">
          <div className="eyebrow mb-2 hidden px-1 lg:block">This computer</div>
          <div className="lg:rounded-xl lg:border lg:border-neutral-800 lg:bg-neutral-900/60 lg:p-3">{status}</div>
          {health && <div className="mt-3 hidden px-1 text-[11px] text-neutral-600 lg:block">ReelForge v{health.version} · runs locally</div>}
        </div>
      </aside>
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
