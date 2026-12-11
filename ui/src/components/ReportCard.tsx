import { useEffect, useState } from "react";
import { netError, type ApiErrorBody, type Judge } from "../api";

const PARTS: [string, string][] = [
  ["cuts", "Cuts"],
  ["transitions", "Transitions"],
  ["captions", "Caption timing"],
  ["place", "Caption place"],
  ["size", "Caption size"],
  ["look", "Caption look"],
  ["font", "Letters"],
  ["motion", "Caption motion"],
  ["camera", "Camera moves"],
  ["colour", "Colour and light"],
];

/** The Judge's report: how alike the edit and the reel are, part by part, and every difference with both frames. */
export default function ReportCard({
  load,
  still,
  onError,
}: {
  load: () => Promise<Judge>;
  still: (side: "reel" | "edit", ms: number) => string;
  onError: (e: ApiErrorBody) => void;
}) {
  const [j, setJ] = useState<Judge | null>(null);
  const [busy, setBusy] = useState(true);
  const [open, setOpen] = useState<number | null>(0);
  useEffect(() => {
    let live = true;
    setBusy(true);
    load()
      .then((x) => live && setJ(x))
      .catch((e) => live && onError(netError(e)))
      .finally(() => live && setBusy(false));
    return () => {
      live = false;
    };
  }, [load, onError]);

  if (busy)
    return (
      <p className="py-8 text-soft">
        Putting the edit next to the reel… The first time takes about half a
        minute.
      </p>
    );
  if (!j) return null;
  const f = j.findings.filter((x) => x.severity >= 0.25);
  return (
    <div data-testid="report-card">
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <span className="display text-[44px] leading-none tabular-nums">
          {Math.round(j.match)}%
        </span>
        <span className="text-soft">alike, next to the reel</span>
      </div>
      <dl className="mt-4 grid gap-x-6 gap-y-2 sm:grid-cols-2">
        {PARTS.filter(([k]) => j.scores[k] != null).map(([k, label]) => {
          const v = Math.round(j.scores[k]);
          return (
            <div
              key={k}
              className="grid grid-cols-[8.5rem_1fr_2.5rem] items-center gap-2 text-[15px]"
            >
              <dt>{label}</dt>
              <dd className="h-2 overflow-hidden rounded-full bg-wash">
                <span
                  className={`block h-full rounded-full ${v >= 85 ? "bg-blue" : v >= 60 ? "bg-sun" : "bg-coral"}`}
                  style={{ width: `${v}%` }}
                />
              </dd>
              <dd className="text-right tabular-nums">{v}</dd>
            </div>
          );
        })}
      </dl>
      {f.length > 0 ? (
        <>
          <h3 className="mt-5 font-semibold">What is different</h3>
          <ul className="mt-2 divide-y divide-line">
            {f.slice(0, 14).map((x, i) => (
              <li key={i} className="py-2">
                <button
                  type="button"
                  aria-expanded={open === i}
                  className="flex w-full items-start gap-3 text-left"
                  onClick={() => setOpen(open === i ? null : i)}
                >
                  <span
                    className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ${x.severity >= 0.6 ? "bg-coral" : x.severity >= 0.4 ? "bg-sun" : "bg-[#c4c6cf]"}`}
                    aria-hidden
                  />
                  <span className="min-w-0 flex-1">
                    {x.say}
                    {!x.fixable && (
                      <span className="text-soft">
                        {" "}
                        It can’t fix this by itself.
                      </span>
                    )}
                  </span>
                  <span className="shrink-0 text-[14px] tabular-nums text-soft">
                    {x.at.toFixed(1)} s
                  </span>
                </button>
                {open === i && (
                  <div className="mt-2 grid grid-cols-2 gap-2">
                    {(["reel", "edit"] as const).map((side) => (
                      <figure key={side}>
                        <img
                          src={still(side, Math.round(x.at * 1000 + 120))}
                          alt=""
                          loading="lazy"
                          className="w-full rounded-xl bg-ink"
                        />
                        <figcaption className="mt-1 text-[13px] text-soft">
                          {side === "reel" ? "The reel" : "Its edit"}
                        </figcaption>
                      </figure>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="mt-4">Nothing important is different.</p>
      )}
    </div>
  );
}
