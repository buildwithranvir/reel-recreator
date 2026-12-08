/** The name, the two places to go, and whatever the page adds. tone: the colour it stands on. */
export default function Top({ tone, at, children }: { tone: "dark" | "light"; at: "recreate" | "train"; children?: React.ReactNode }) {
  const ink = tone === "dark" ? "text-white" : "text-ink";
  const link = (key: typeof at, href: string, label: string) => (
    <a href={href} aria-current={at === key ? "page" : undefined} className={`rounded-full px-3.5 py-1.5 font-semibold ${at === key ? (tone === "dark" ? "bg-white text-ink" : "bg-ink text-white") : "hover:underline underline-offset-4"}`}>
      {label}
    </a>
  );
  return (
    <header className={`flex flex-wrap items-center gap-x-6 gap-y-2 px-5 py-4 lg:px-10 ${ink}`}>
      <a href="#/" className="display text-[22px] leading-none" translate="no">
        REEL RECREATOR
      </a>
      <nav aria-label="Main" className="flex gap-1">
        {link("recreate", "#/", "Recreate")}
        {link("train", "#/train", "Train the model")}
      </nav>
      {children}
    </header>
  );
}
