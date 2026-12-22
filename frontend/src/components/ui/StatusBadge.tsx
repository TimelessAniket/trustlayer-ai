import { Badge } from "./Badge";
import type { BadgeVariant } from "./Badge";

const STATUS_VARIANT_MAP: Record<string, BadgeVariant> = {
  // Trace / run / evaluation statuses
  completed: "success",
  passed: "success",
  active: "success",
  running: "info",
  pending: "neutral",
  skipped: "neutral",
  inactive: "neutral",
  revoked: "danger",
  failed: "danger",
  error: "danger",
  warning: "warning",
  // Project roles
  owner: "info",
  admin: "indigo",
  member: "success",
  viewer: "neutral",
};

export interface StatusBadgeProps {
  status: string;
  label?: string;
  className?: string;
}

export function StatusBadge({ status, label, className = "" }: StatusBadgeProps) {
  const key = status.trim().toLowerCase();
  const variant = STATUS_VARIANT_MAP[key] ?? "neutral";
  return (
    <Badge variant={variant} className={`uppercase ${className}`}>
      {label ?? status}
    </Badge>
  );
}
