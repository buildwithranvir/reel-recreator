const STEPS: [string, string][] = [
  ["Drop a reel", "ReelForge finds every cut, zoom, transition, caption and beat."],
  ["Film what is missing", "You get a short list of clips to record, with how to film each one."],
  ["Get your edit", "The same edit with you in it: a finished video and a CapCut project."],
  ["Or take the layers", "Music, vocals, captions and shots of the original, each on its own."],
];

/** What ReelForge does, in the order it happens. */
export default function HowItWorks() {
  return (
    <ol className="grid gap-x-10 gap-y-7 sm:grid-cols-2 lg:grid-cols-4">
      {STEPS.map(([title, text], i) => (
        <li key={title} className="border-t-2 border-neutral-700 pt-4">
          <h3 className="text-[17px] font-semibold text-white">
            {i < 3 && <span className="mr-2 tabular-nums text-go">{i + 1}</span>}
            {title}
          </h3>
          <p className="mt-1.5 max-w-[34ch] text-[15px] leading-snug text-neutral-300">{text}</p>
        </li>
      ))}
    </ol>
  );
}
