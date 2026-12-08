import { useEffect, useState } from "react";
import { api, ApiError, fmtDate, type ApiErrorBody, type TasteData } from "../api";
import ErrorBox from "../components/ErrorBox";

/** What ReelForge has learned about how the user likes their edits. */
export default function Learning() {
  const [t, setT] = useState<TasteData | null>(null);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const load = () => api.taste().then(setT).catch((e) => setErr(e instanceof ApiError ? e.body : { code: "network", message: String(e), fix: "" }));
  useEffect(() => {
    load();
  }, []);

  async function forget() {
    if (!confirm("Forget everything it learned from your verdicts and changes?")) return;
    await api.forgetTaste().catch(() => undefined);
    load();
  }

  if (!t) return <div className="p-10">{err ? <ErrorBox error={err} /> : "Loading…"}</div>;
  const bars = (title: string, d: Record<string, number>) => {
    const rows = Object.entries(d).sort((a, b) => b[1] - a[1]);
    const max = Math.max(...rows.map((r) => r[1]));
    return (
      <section>
        <h2 className="heading">{title}</h2>
        <ul className="mt-3 space-y-1.5">
          {rows.map(([k, v]) => (
            <li key={k} className="grid grid-cols-[170px_1fr] items-center gap-3 text-[15px]">
              <span className="text-neutral-200">{t.names[k] ?? k}</span>
              <span className="h-3 bg-go" style={{ width: `${Math.max(2, (v / max) * 100)}%` }} role="img" aria-label={`${Math.round((v / max) * 100)} out of 100`} />
            </li>
          ))}
        </ul>
      </section>
    );
  };

  return (
    <div className="px-5 py-10 lg:px-12">
      <h1 className="page-title">What it has learned</h1>
      <p className="mt-2 max-w-[60ch] text-[16px] text-neutral-300">
        Every time you rate an edit or change something in it, this shifts. The next edit is planned with it.
        {t.edits > 0 && ` ${t.edits} ${t.edits === 1 ? "edit" : "edits"} so far.`}
      </p>
      <div className="mt-10 grid gap-x-16 gap-y-10 lg:grid-cols-2">
        <div className="space-y-9">
          {bars("How shots change, most used first", t.tr)}
          {bars("Key words", t.text)}
          {bars("On you", t.fx)}
        </div>
        <section>
          <h2 className="heading">Lessons</h2>
          {t.log.length + t.notes.length === 0 && <p className="mt-4 text-neutral-300">Nothing yet. Rate your first edit and it starts here.</p>}
          <ul className="mt-5 space-y-4">
            {[...t.log.map((x) => ({ ...x, reel: "" })), ...t.notes]
              .sort((a, b) => b.when - a.when)
              .map((x, i) => (
                <li key={i}>
                  <div className="text-[16px] text-white">{x.reel ? `“${x.text}”` : x.text}</div>
                  <div className="text-[13px] text-neutral-400">
                    {fmtDate(x.when)}
                    {x.reel && `, your note on ${x.reel}`}
                  </div>
                </li>
              ))}
          </ul>
          {t.log.length > 0 && (
            <button className="btn mt-8" onClick={forget}>
              Forget it all
            </button>
          )}
        </section>
      </div>
    </div>
  );
}
