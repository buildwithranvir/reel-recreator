import { useCallback, useEffect, useState } from "react";
import { api, HOSTED, type Job } from "./api";
import Editor from "./Editor";
import Start from "./Start";

const idOf = () => window.location.hash.match(/^#\/(?:project|job)\/([\w-]+)/)?.[1] ?? null;

export function go(id: string | null) {
  window.location.hash = id ? `/project/${id}` : "/";
}

/** One page: choose a reel, then edit it. */
export default function App() {
  const [id, setId] = useState(idOf);
  const [up, setUp] = useState<boolean | null>(null); // is ReelForge running on this computer?
  const [jobs, setJobs] = useState<Job[] | null>(null);

  useEffect(() => {
    const on = () => setId(idOf());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  const refresh = useCallback(
    () =>
      api
        .jobs()
        .then((j) => (setJobs(j), setUp(true)))
        .catch(() => setUp(false)),
    [],
  );
  useEffect(() => {
    refresh();
    const t = window.setInterval(refresh, up === false ? 3000 : 10000);
    return () => window.clearInterval(t);
  }, [refresh, up, id]);

  if (up === null) return null;
  if (id && (up || !HOSTED)) return <Editor key={id} id={id} jobs={jobs ?? []} down={!up} onJobs={refresh} />;
  return <Start up={up} jobs={jobs ?? []} onJobs={refresh} />;
}
