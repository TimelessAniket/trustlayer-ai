export function formatLatency(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return "—";
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

export function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

/**
 * Formats a nullable backend Decimal cost string without assuming a currency symbol.
 * Unavailable values always render as "—" (never "$0.00").
 */
export function formatNullableCost(cost: string | null | undefined): string {
  if (cost === null || cost === undefined) return "—";
  const trimmed = cost.trim();
  return trimmed === "" ? "—" : trimmed;
}

export function parseTimestampMs(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const ms = new Date(iso).getTime();
  return Number.isFinite(ms) ? ms : null;
}

export function computeTraceDurationMs(
  startIso: string | null | undefined,
  endIso: string | null | undefined,
  totalLatencyMs: number | null | undefined,
): number | null {
  if (typeof totalLatencyMs === "number" && Number.isFinite(totalLatencyMs) && totalLatencyMs >= 0) {
    return totalLatencyMs;
  }
  const start = parseTimestampMs(startIso);
  const end = parseTimestampMs(endIso);
  if (start !== null && end !== null && end >= start) {
    return end - start;
  }
  return null;
}
