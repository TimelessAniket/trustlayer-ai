import type { HTMLAttributes } from "react";

export type BadgeVariant = "neutral" | "info" | "success" | "warning" | "danger" | "indigo";

const VARIANT_CLASSES: Record<BadgeVariant, string> = {
  neutral: "border-slate-600 bg-slate-800/80 text-slate-300",
  info: "border-sky-500/40 bg-sky-950/60 text-sky-300",
  success: "border-emerald-500/40 bg-emerald-950/60 text-emerald-300",
  warning: "border-amber-500/40 bg-amber-950/60 text-amber-300",
  danger: "border-rose-500/40 bg-rose-950/60 text-rose-300",
  indigo: "border-indigo-500/40 bg-indigo-950/60 text-indigo-300",
};

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  variant?: BadgeVariant;
}

export function Badge({ variant = "neutral", className = "", children, ...props }: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold ${VARIANT_CLASSES[variant]} ${className}`}
      {...props}
    >
      {children}
    </span>
  );
}
