import { Button } from "./Button";

export interface PaginationProps {
  total: number;
  limit: number;
  offset: number;
  onPageChange: (nextOffset: number) => void;
  disabled?: boolean;
}

export function Pagination({
  total,
  limit,
  offset,
  onPageChange,
  disabled = false,
}: PaginationProps) {
  const safeLimit = Math.max(1, limit);
  const start = total === 0 ? 0 : offset + 1;
  const end = Math.min(total, offset + safeLimit);
  const hasPrev = offset > 0;
  const hasNext = offset + safeLimit < total;

  return (
    <nav
      aria-label="Pagination"
      className="flex flex-wrap items-center justify-between gap-3 pt-3 text-xs text-slate-400"
    >
      <p>
        Showing <span className="font-medium text-slate-200">{start}</span>–
        <span className="font-medium text-slate-200">{end}</span> of{" "}
        <span className="font-medium text-slate-200">{total}</span>
      </p>
      <div className="flex items-center gap-2">
        <Button
          variant="secondary"
          size="sm"
          disabled={disabled || !hasPrev}
          onClick={() => onPageChange(Math.max(0, offset - safeLimit))}
        >
          Previous
        </Button>
        <Button
          variant="secondary"
          size="sm"
          disabled={disabled || !hasNext}
          onClick={() => onPageChange(offset + safeLimit)}
        >
          Next
        </Button>
      </div>
    </nav>
  );
}
