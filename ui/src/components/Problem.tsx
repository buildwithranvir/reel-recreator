import type { ApiErrorBody } from "../api";

/** What went wrong and what to do about it. */
export default function Problem({ error, onClose, className = "" }: { error: ApiErrorBody | null | undefined; onClose?: () => void; className?: string }) {
  if (!error) return null;
  return (
    <div role="alert" className={`flex items-start gap-4 bg-[#fdecea] px-4 py-2.5 text-[15px] text-[#8c1a12] ${className}`}>
      <p className="min-w-0 flex-1 break-words">
        <b className="font-semibold">{error.message}</b> {error.fix}
      </p>
      {onClose && (
        <button type="button" className="font-medium underline-offset-4 hover:underline" onClick={onClose}>
          Dismiss
        </button>
      )}
    </div>
  );
}
