export function Toggle({ on, onChange, label }: { on: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      onClick={() => onChange(!on)}
      className={`relative h-6 w-11 shrink-0 rounded-full transition-colors ${on ? "bg-go" : "bg-neutral-700"}`}
    >
      <span className={`absolute left-1 top-1 h-4 w-4 rounded-full transition-transform ${on ? "translate-x-5 bg-ink" : "bg-neutral-100"}`} />
    </button>
  );
}
