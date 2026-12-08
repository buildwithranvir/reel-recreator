import { useEffect, useState } from "react";
import { api, HOSTED, type Health } from "./api";
import Logo, { Dot } from "./components/Logo";
import Clips from "./screens/Clips";
import Connect from "./screens/Connect";
import Home from "./screens/Home";
import Learning from "./screens/Learning";
import Project, { type Tab } from "./screens/Project";
import ReviewScreen from "./screens/Review";

type Route =
  | { name: "home" }
  | { name: "clips" }
  | { name: "learning" }
  | { name: "project"; id: string; tab: Tab | null }
  | { name: "review"; id: string };

function parse(hash: string): Route {
  const [page, id, tab] = hash.replace(/^#\/?/, "").split("/");
  if ((page === "project" || page === "job") && id) return { name: "project", id, tab: tab === "shots" || tab === "edit" || tab === "layers" ? tab : null };
  if (page === "review" && id) return { name: "review", id };
  if (page === "clips") return { name: "clips" };
  if (page === "learning") return { name: "learning" };
  return { name: "home" };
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

  // The hosted web app keeps checking, so it connects as soon as ReelForge starts on this computer.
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
    const t = window.setInterval(check, engineDown ? 3000 : 20000);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [tick, engineDown]);

  const nav = (label: string, href: string, here: boolean) => (
    <a href={href} aria-current={here ? "page" : undefined} className={`border-b-2 py-4 font-semibold ${here ? "border-go text-white" : "border-transparent text-neutral-300 hover:text-white"}`}>
      {label}
    </a>
  );
  const offline = HOSTED && !health;

  return (
    <div className="flex h-full flex-col">
      <header className="flex shrink-0 items-center gap-x-5 border-b border-neutral-800 px-5 sm:gap-x-8 lg:px-12">
        <a href="#/" className="flex items-center gap-2.5" aria-label="ReelForge home">
          <Logo size={28} />
          <span className="hidden text-[18px] font-semibold text-white sm:inline">ReelForge</span>
        </a>
        {!offline && (
          <nav className="flex gap-x-5 text-[15px] sm:gap-x-7">
            {nav("Projects", "#/", route.name === "home" || route.name === "project" || route.name === "review")}
            {nav("My clips", "#/clips", route.name === "clips")}
            {nav("Learning", "#/learning", route.name === "learning")}
          </nav>
        )}
        <div data-testid="engine-status" className="ml-auto flex items-center gap-2 py-4 text-[13px] text-neutral-300">
          <Dot tone={engineDown ? "warn" : health ? "ok" : "busy"} />
          <span data-testid={health ? "device" : undefined}>{engineDown ? "Not running" : health ? "Ready" : "Connecting"}</span>
        </div>
      </header>
      <main className="min-h-0 flex-1 overflow-auto">
        {offline ? (
          <Connect checking={checking} onRetry={() => setTick((n) => n + 1)} />
        ) : (
          <>
            {route.name === "home" && <Home />}
            {route.name === "clips" && <Clips />}
            {route.name === "learning" && <Learning />}
            {route.name === "project" && <Project key={route.id} id={route.id} tab={route.tab} health={health} />}
            {route.name === "review" && <ReviewScreen id={route.id} />}
          </>
        )}
      </main>
    </div>
  );
}
