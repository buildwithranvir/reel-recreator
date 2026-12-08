/** A frame of film with the one that matters lit up. */
export default function Logo({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect x="1" y="5" width="30" height="22" rx="3" fill="#070908" />
      <rect x="9" y="11" width="14" height="10" rx="1.5" fill="#ffd23f" />
      <path d="M1 11h6v10H1zM25 11h6v10h-6z" fill="#3a5a51" />
      {[4, 10, 16, 22].map((x) => (
        <g key={x} fill="#cfe0d8">
          <rect x={x} y="7" width="3" height="2" rx=".6" />
          <rect x={x} y="23" width="3" height="2" rx=".6" />
        </g>
      ))}
    </svg>
  );
}

export function Dot({ tone }: { tone: "ok" | "warn" | "off" | "busy" }) {
  const c = { ok: "bg-emerald-400", warn: "bg-amber-400", off: "bg-neutral-600", busy: "bg-go animate-pulse" }[tone];
  return <span className={`inline-block h-2 w-2 shrink-0 rounded-full ${c}`} />;
}
