export default function Logo({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <defs>
        <linearGradient id="rf-g" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#ffa070" />
          <stop offset="1" stopColor="#e2431a" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="8" fill="#161a22" stroke="#343a46" />
      <rect x="7" y="6" width="5" height="20" rx="1.5" fill="url(#rf-g)" />
      <rect x="14" y="10" width="5" height="16" rx="1.5" fill="url(#rf-g)" opacity=".75" />
      <rect x="21" y="14" width="5" height="12" rx="1.5" fill="url(#rf-g)" opacity=".5" />
    </svg>
  );
}

export function Dot({ tone }: { tone: "ok" | "warn" | "off" | "busy" }) {
  const c = { ok: "bg-emerald-400", warn: "bg-amber-400", off: "bg-neutral-600", busy: "bg-ember-400 animate-pulse" }[tone];
  return <span className={`inline-block h-1.5 w-1.5 shrink-0 rounded-full ${c}`} />;
}
