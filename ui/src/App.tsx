import { useCallback, useEffect, useState } from "react";
import { api, HOSTED, type Job } from "./api";
import Project, { type Step } from "./Project";
import ReelEditor from "./ReelEditor";
import Start from "./Start";
import Train from "./Train";
import { steadily } from "./steady";

type Place = { page: "recreate" } | { page: "train" } | { page: "editor" } | { page: "project"; id: string; step: Step | null };

function placeOf(): Place {
  const [page, id, step] = window.location.hash.replace(/^#\/?/, "").split("/");
  if (page === "train" || (page === "editor" && ["ai", "reels", "creators"].includes(id))) return { page: "train" };
  if ((page === "project" || page === "job") && id) return { page: "project", id, step: (["reel", "clips", "edit"] as const).find((s) => s === step) ?? null };
  return { page: page === "editor" ? "editor" : "recreate" };
}

export function go(path: string) {
  window.location.hash = path;
}

/** The user shut it down on this page. */
export const OFF = "reel-recreator-off";

export default function App() {
  const [place, setPlace] = useState(placeOf);
  const [up, setUp] = useState<boolean | null>(null); // is it running on this computer?
  const [jobs, setJobs] = useState<Job[]>([]);

  useEffect(() => {
    const on = () => {
      setPlace(placeOf());
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  const [off, setOff] = useState<"" | "closing" | "closed">("");
  useEffect(() => {
    const on = () => setOff("closing");
    window.addEventListener(OFF, on);
    return () => window.removeEventListener(OFF, on);
  }, []);

  const refresh = useCallback(() => api.jobs().then((j) => (setJobs(j), setUp(true), setOff((o) => (o === "closed" ? "" : o)))).catch(() => (setUp(false), setOff((o) => o && "closed"))), []);
  useEffect(() => {
    refresh();
    return steadily(refresh, off === "closing" ? 500 : up === false ? 3000 : 10000);
  }, [refresh, up, place, off]);

  if (off) return <Closed done={off === "closed"} />;
  if (up === null) return <p className="p-10" role="status">Opening Reel Recreator…</p>;
  if (!up && (HOSTED || place.page !== "project")) return <Start up={false} jobs={[]} onJobs={refresh} />;
  if (place.page === "train") return <Train />;
  if (place.page === "project") return <Project key={place.id} id={place.id} step={place.step} down={!up} onJobs={refresh} />;
  if (place.page === "recreate") return <Start up jobs={jobs} onJobs={refresh} />;
  return <ReelEditor />;
}

/** After Shut down. It opens again by itself when the app is started. */
function Closed({ done }: { done: boolean }) {
  return (
    <main className="room grid min-h-full content-center justify-items-center gap-8 px-5 py-12" data-testid="closed">
      <p className="display text-[25px]" translate="no">REEL RECREATOR</p>
      <div role="status" className="w-full max-w-[560px] rounded-[26px] bg-white p-8 text-ink">
        <h1 className="display text-[34px]">{done ? "It is shut down" : "Shutting down…"}</h1>
        <p className="mt-4 text-[17px]">{done ? "Nothing runs any more. You can close this tab." : "This takes a few seconds."}</p>
        {done && <p className="mt-3 text-soft">To use it again, double-click the Reel Recreator icon on your desktop.</p>}
      </div>
    </main>
  );
}
