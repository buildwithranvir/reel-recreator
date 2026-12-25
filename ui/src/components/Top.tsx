/** For a reel that is being recreated: the name, the way back, and its steps. tone: the colour it stands on. */
export default function Top({
  tone,
  children,
}: {
  tone: "dark" | "light";
  children?: React.ReactNode;
}) {
  const ink = tone === "dark" ? "text-white" : "text-ink";
  return (
    <header
      className={`flex flex-wrap items-center gap-x-6 gap-y-2 px-5 py-4 lg:px-10 ${ink}`}
    >
      <a href="#/" className="display text-[22px] leading-none" translate="no">
        REEL RECREATOR
      </a>
      <a href="#/recreate" className="font-semibold underline-offset-4 hover:underline">All recreated reels</a>
      {children}
    </header>
  );
}
