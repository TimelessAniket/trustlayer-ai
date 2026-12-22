import { CopyButton } from "./CopyButton";

export interface JsonViewerProps {
  data: unknown;
  title?: string;
  emptyLabel?: string;
  maxHeightClass?: string;
}

function formatJson(data: unknown): string {
  try {
    return JSON.stringify(data, null, 2);
  } catch {
    return String(data);
  }
}

export function JsonViewer({
  data,
  title,
  emptyLabel = "Not captured",
  maxHeightClass = "max-h-96",
}: JsonViewerProps) {
  const isEmpty = data === null || data === undefined;
  const formatted = isEmpty ? "" : formatJson(data);

  return (
    <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-950/70">
      {(title || !isEmpty) && (
        <div className="flex items-center justify-between gap-2 border-b border-slate-800 bg-slate-900/60 px-3 py-2">
          <span className="text-xs font-semibold text-slate-300">{title ?? "JSON"}</span>
          {!isEmpty && <CopyButton value={formatted} label="Copy JSON" />}
        </div>
      )}
      {isEmpty ? (
        <p className="px-3 py-4 text-xs text-slate-500 italic">{emptyLabel}</p>
      ) : (
        <pre
          className={`${maxHeightClass} overflow-auto p-3 font-mono text-xs leading-relaxed text-slate-200`}
        >
          <code>{formatted}</code>
        </pre>
      )}
    </div>
  );
}
