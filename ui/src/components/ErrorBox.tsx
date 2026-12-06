import type { ApiErrorBody } from "../api";

export default function ErrorBox({ error, title }: { error: ApiErrorBody | null | undefined; title?: string }) {
  if (!error) return null;
  return (
    <div role="alert" data-testid="error-box" className="rounded border border-red-900 bg-red-950/50 px-3 py-2">
      <div className="font-medium text-red-300">{title ?? error.message}</div>
      {title && <div className="text-red-200">{error.message}</div>}
      {error.fix && (
        <div className="mt-1 text-neutral-300">
          <span className="text-neutral-500">Fix: </span>
          {error.fix}
        </div>
      )}
      <div className="mt-1 font-mono text-[10px] text-neutral-600">{error.code}</div>
    </div>
  );
}
