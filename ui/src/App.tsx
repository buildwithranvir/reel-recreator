import { useEffect, useState } from "react";
import { api, type Health } from "./api";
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

  useEffect(() => {
    const on = () => setRoute(parse(window.location.hash));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
  }, []);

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
        {route.name === "new" && <NewJob health={health} />}
        {route.name === "history" && <History />}
        {route.name === "job" && <JobView id={route.id} health={health} />}
        {route.name === "review" && <ReviewScreen id={route.id} />}
      </main>
    </div>
  );
}
