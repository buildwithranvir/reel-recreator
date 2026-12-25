import { useCallback, useEffect, useState } from "react";
import { api, HOSTED, type Job } from "./api";
import Project, { type Step } from "./Project";
import ReelEditor from "./ReelEditor";
import Start from "./Start";
import Train from "./Train";

type Place = { page: "recreate" } | { page: "train" } | { page: "editor" } | { page: "project"; id: string; step: Step | null };

function placeOf(): Place {
  const [page, id, step] = window.location.hash.replace(/^#\/?/, "").split("/");
  if (page === "train" || page === "recreate") return { page };
  if ((page === "project" || page === "job") && id) return { page: "project", id, step: (["reel", "clips", "edit"] as const).find((s) => s === step) ?? null };
  return { page: "editor" };
}

export function go(path: string) {
  window.location.hash = path;
}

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

  const refresh = useCallback(() => api.jobs().then((j) => (setJobs(j), setUp(true))).catch(() => setUp(false)), []);
  useEffect(() => {
    refresh();
    const t = window.setInterval(refresh, up === false ? 3000 : 10000);
    return () => window.clearInterval(t);
  }, [refresh, up, place]);

  if (up === null) return <p className="p-10" role="status">Opening Reel Recreator…</p>;
  if (!up && (HOSTED || place.page !== "project")) return <Start up={false} jobs={[]} onJobs={refresh} />;
  if (place.page === "train") return <Train />;
  if (place.page === "project") return <Project key={place.id} id={place.id} step={place.step} down={!up} onJobs={refresh} />;
  if (place.page === "recreate") return <Start up jobs={jobs} onJobs={refresh} />;
  return <ReelEditor />;
}
