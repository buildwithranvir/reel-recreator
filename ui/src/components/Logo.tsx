/** Two cuts, joined. */
export default function Logo({ size = 24 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <path d="M2 5a2 2 0 0 1 2-2h9l-4 18H4a2 2 0 0 1-2-2z" fill="#14151a" />
      <path d="M15 3h5a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-9z" fill="#2149f5" />
    </svg>
  );
}
