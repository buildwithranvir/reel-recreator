import { useEffect, useState } from "react";
import { api, ApiError, type ApiErrorBody, type Clip } from "../api";
import ClipGrid from "../components/ClipGrid";
import ErrorBox from "../components/ErrorBox";

export default function Clips() {
  const [clips, setClips] = useState<Clip[] | null>(null);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const load = () =>
    api
      .clips()
      .then(setClips)
      .catch((e) => setErr(e instanceof ApiError ? e.body : { code: "network", message: String(e), fix: "" }));
  useEffect(() => {
    load();
  }, []);

  async function remove(c: Clip) {
    if (!confirm(`Delete ${c.name}? Finished videos stay, but an edit that uses this clip cannot be changed any more.`)) return;
    try {
      await api.removeClip(c.id);
      load();
    } catch (e) {
      setErr(e instanceof ApiError ? e.body : null);
    }
  }

  return (
    <div className="space-y-6 px-5 py-10 lg:px-12">
      <div>
        <h1 className="page-title">My clips</h1>
        <p className="mt-2 max-w-[60ch] text-[16px] text-neutral-300">
          Every edit is made from these. More variety gives better edits: faces, hands, walking, places, day and night.
        </p>
      </div>
      <ErrorBox error={err} />
      <ClipGrid clips={clips} onRemove={remove} onAdded={load} onError={setErr} />
    </div>
  );
}
