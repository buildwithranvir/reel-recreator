import { useEffect, useState } from "react";
import { api, type Training } from "../api";

/** The name, the two places to go, whether it is training right now, and whatever the page adds. tone: the colour it stands on. */
export default function Top({
  tone,
  at,
  children,
}: {
  tone: "dark" | "light";
  at: "recreate" | "editor" | "train";
  children?: React.ReactNode;
}) {
  const ink = tone === "dark" ? "text-white" : "text-ink";
  const link = (key: typeof at, href: string, label: string) => (
    <a
      href={href}
      aria-current={at === key ? "page" : undefined}
      className={`rounded-full px-3 py-1.5 font-semibold sm:px-3.5 ${at === key ? (tone === "dark" ? "bg-white text-ink" : "bg-ink text-white") : "hover:underline underline-offset-4"}`}
    >
      {label}
    </a>
  );
  return (
    <header
      className={`flex flex-wrap items-center gap-x-6 gap-y-2 px-5 py-4 lg:px-10 ${ink}`}
    >
      <a href="#/" className="display text-[22px] leading-none" translate="no">
        REEL RECREATOR
      </a>
      <nav aria-label="Main" className="-mx-1 flex flex-wrap gap-1 max-sm:order-3 max-sm:mx-0 max-sm:basis-full max-sm:gap-0">
        {link("recreate", "#/", "Recreate")}
        {link("editor", "#/editor", "Reel Editor")}
        {link("train", "#/train", "Train the model")}
      </nav>
      {at !== "train" && <Pulse />}
      {children}
    </header>
  );
}

/** Training, in one glance: is it practising, and how good its edits are now. */
function Pulse() {
  const [t, setT] = useState<Training | null>(null);
  useEffect(() => {
    let live = true;
    const get = () =>
      api
        .training()
        .then((x) => live && setT(x))
        .catch(() => undefined);
    get();
    const timer = window.setInterval(get, 15000);
    return () => {
      live = false;
      window.clearInterval(timer);
    };
  }, []);
  if (!t || !t.reels.length) return null;
  const on = t.status === "training";
  return (
    <a
      href="#/train"
      data-testid="pulse"
      className="ml-auto flex items-center gap-2 rounded-full px-3 py-1.5 max-sm:order-2 max-sm:pr-0 text-[15px] hover:underline underline-offset-4"
      title={on && t.now ? `Practising ${t.now.reel}` : "Training"}
    >
      <span
        className={`h-2 w-2 rounded-full ${on ? "animate-pulse bg-sun" : "bg-current opacity-50"}`}
        aria-hidden
      />
      {on ? "Training" : t.status === "paused" ? "Training paused" : "Trained"}
      {t.week.avg != null && (
        <b className="font-semibold tabular-nums">{Math.round(t.week.avg)}</b>
      )}
    </a>
  );
}
