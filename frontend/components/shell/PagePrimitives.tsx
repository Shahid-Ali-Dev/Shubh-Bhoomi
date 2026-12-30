// frontend/components/shell/PagePrimitives.tsx
"use client";

import type { LucideIcon } from "lucide-react";
import { AlertTriangle, X } from "lucide-react";
import { useBodyScrollLock } from "./useBodyScrollLock";

export function PageHeader({
  icon: Icon,
  title,
  subtitle,
  badge,
  actions,
}: {
  icon: LucideIcon;
  title: string;
  subtitle: string;
  badge?: React.ReactNode;
  actions?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-[#1B365D] to-[#0F766E] text-white shadow-xs">
            <Icon className="h-4 w-4" />
          </span>
          <h1 className="text-lg font-bold tracking-tight text-slate-900 sm:text-xl">
            {title}
          </h1>
          {badge}
        </div>
        <p className="mt-1 text-xs leading-relaxed text-slate-500 sm:pl-10">
          {subtitle}
        </p>
      </div>
      {actions ? (
        <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto sm:justify-end">
          {actions}
        </div>
      ) : null}
    </div>
  );
}

type AccentTone = "navy" | "teal" | "blue" | "violet" | "amber" | "rose" | "emerald";

const TONE_MAP: Record<AccentTone, { bar: string; iconBg: string; val: string }> = {
  navy: { bar: "bg-[#1B365D]", iconBg: "bg-[#1B365D]/10 text-[#1B365D]", val: "text-slate-900" },
  teal: { bar: "bg-[#0F766E]", iconBg: "bg-teal-50 text-[#0F766E]", val: "text-[#0F766E]" },
  blue: { bar: "bg-blue-600", iconBg: "bg-blue-50 text-blue-700", val: "text-slate-900" },
  violet: { bar: "bg-violet-600", iconBg: "bg-violet-50 text-violet-700", val: "text-slate-900" },
  amber: { bar: "bg-amber-500", iconBg: "bg-amber-50 text-amber-700", val: "text-amber-700" },
  rose: { bar: "bg-rose-600", iconBg: "bg-rose-50 text-rose-700", val: "text-rose-700" },
  emerald: { bar: "bg-emerald-600", iconBg: "bg-emerald-50 text-emerald-700", val: "text-emerald-700" },
};

/**
 * Unified single-row metrics ribbon (desktop: 1 horizontal row with crisp vertical dividers;
 * mobile: clean 2-column hairline-divided grid inside the same rounded surface).
 */
export function KpiRibbon({
  children,
  count = 4,
}: {
  children: React.ReactNode;
  count?: number;
}) {
  const lgCols =
    count >= 6
      ? "lg:grid-cols-6"
      : count === 5
        ? "lg:grid-cols-5"
        : count === 3
          ? "lg:grid-cols-3"
          : "lg:grid-cols-4";
  return (
    <section
      className={`overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xs grid grid-cols-2 ${lgCols} [&>*]:border-b [&>*]:border-r [&>*]:border-slate-100 lg:[&>*]:border-b-0 [&>*:nth-child(2n)]:border-r-0 lg:[&>*:nth-child(2n)]:border-r lg:[&>*:last-child]:border-r-0 max-lg:[&>*:last-child:nth-child(odd)]:col-span-2 max-lg:[&>*:last-child:nth-child(odd)]:border-r-0 max-lg:[&>*:last-child]:border-b-0 max-lg:[&>*:nth-last-child(2):nth-child(odd)]:border-b-0`}
    >
      {children}
    </section>
  );
}

export function KpiCard({
  label,
  value,
  sub,
  icon: Icon,
  tone = "navy",
  onClick,
  active = false,
  title,
}: {
  label: string;
  value: string | number;
  sub?: React.ReactNode;
  icon: LucideIcon;
  tone?: AccentTone;
  onClick?: () => void;
  active?: boolean;
  title?: string;
}) {
  const t = TONE_MAP[tone];
  const Comp = onClick ? "button" : "div";
  return (
    <Comp
      type={onClick ? "button" : undefined}
      onClick={onClick}
      className={`group relative flex w-full min-w-0 flex-col justify-between px-3.5 py-3 text-left transition duration-150 sm:px-4 sm:py-3.5 ${
        onClick ? "cursor-pointer hover:bg-slate-50/90" : ""
      } ${active ? "bg-teal-50/60" : "bg-white"}`}
    >
      <span
        className={`pointer-events-none absolute inset-x-0 top-0 h-0.5 transition-opacity ${t.bar} ${
          active ? "opacity-100" : "opacity-0 group-hover:opacity-75"
        }`}
      />
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <p className="truncate text-[10px] font-semibold uppercase tracking-wide text-slate-500">
            {label}
          </p>
          <p
            title={title}
            className={`mt-1 truncate text-lg font-bold leading-tight tracking-tight tabular-nums sm:text-xl ${t.val}`}
          >
            {value}
          </p>
        </div>
        <div className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-lg ${t.iconBg}`}>
          <Icon className="h-3.5 w-3.5" />
        </div>
      </div>
      {sub ? (
        <div className="mt-1 truncate text-[10.5px] text-slate-500">{sub}</div>
      ) : null}
    </Comp>
  );
}

export function StatusPill({
  status,
  className = "",
}: {
  status: string;
  className?: string;
}) {
  const low = (status || "").toLowerCase();
  let cls = "bg-slate-100 text-slate-700 ring-slate-500/15";
  if (["replied", "active", "verified", "sent", "delivered", "opened", "clicked", "qualified", "approved"].some((k) => low.includes(k))) {
    cls = "bg-emerald-50 text-emerald-700 ring-emerald-600/20";
  } else if (["waiting", "scheduled", "paused", "dry_run", "draft", "bot-protected", "403", "warning"].some((k) => low.includes(k))) {
    cls = "bg-amber-50 text-amber-800 ring-amber-600/20";
  } else if (["bounced", "unsubscribed", "failed", "disqualified", "error", "invalid"].some((k) => low.includes(k))) {
    cls = "bg-rose-50 text-rose-700 ring-rose-600/20";
  } else if (["completed"].some((k) => low.includes(k))) {
    cls = "bg-blue-50 text-blue-700 ring-blue-600/20";
  }

  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10.5px] font-semibold ring-1 ring-inset whitespace-nowrap ${cls} ${className}`}
    >
      {status.replace(/_/g, " ")}
    </span>
  );
}

export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
}: {
  icon: LucideIcon;
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-white px-6 py-12 text-center">
      <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-400">
        <Icon className="h-6 w-6" />
      </div>
      <h3 className="mt-3 text-sm font-bold text-slate-800">{title}</h3>
      <p className="mt-1 max-w-sm text-xs leading-relaxed text-slate-500">{description}</p>
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

export function KpiStripSkeleton({ count = 4 }: { count?: number }) {
  return (
    <KpiRibbon count={count}>
      {Array.from({ length: count }).map((_, i) => (
        <div key={i} className="bg-white px-4 py-3.5">
          <div className="flex items-start justify-between gap-2">
            <div className="flex-1 space-y-2">
              <div className="h-2.5 w-20 animate-pulse rounded bg-slate-200" />
              <div className="h-5 w-14 animate-pulse rounded bg-slate-200" />
              <div className="h-2 w-24 animate-pulse rounded bg-slate-100" />
            </div>
            <div className="h-7 w-7 animate-pulse rounded-lg bg-slate-100" />
          </div>
        </div>
      ))}
    </KpiRibbon>
  );
}

export function ChartCardSkeleton({
  title,
  heightClass = "h-64",
}: {
  title?: string;
  heightClass?: string;
}) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
      <div className="flex items-center justify-between gap-2">
        <div className="space-y-1.5">
          {title ? (
            <h2 className="text-sm font-bold text-slate-800">{title}</h2>
          ) : (
            <div className="h-4 w-44 animate-pulse rounded bg-slate-200" />
          )}
          <div className="h-2.5 w-60 max-w-full animate-pulse rounded bg-slate-100" />
        </div>
        <div className="h-6 w-24 animate-pulse rounded-full bg-slate-100" />
      </div>
      <div className={`mt-4 flex items-end gap-2 rounded-lg bg-slate-50 p-4 ${heightClass}`}>
        {[35, 58, 42, 75, 62, 85, 54, 70, 48, 80].map((pct, i) => (
          <div
            key={i}
            className="flex-1 animate-pulse rounded-t bg-slate-200/80"
            style={{ height: `${pct}%` }}
          />
        ))}
      </div>
    </div>
  );
}

export function SplitPaneSkeleton() {
  return (
    <div className="grid min-h-[500px] grid-cols-1 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xs lg:grid-cols-12">
      <div className="space-y-2 border-r border-slate-200 bg-slate-50/70 p-3 lg:col-span-4">
        {Array.from({ length: 6 }).map((_, i) => (
          <div key={i} className="space-y-2 rounded-xl border border-slate-200 bg-white p-3">
            <div className="flex justify-between gap-2">
              <div className="h-3 w-32 animate-pulse rounded bg-slate-200" />
              <div className="h-2.5 w-10 animate-pulse rounded bg-slate-100" />
            </div>
            <div className="h-2.5 w-44 animate-pulse rounded bg-slate-100" />
            <div className="flex gap-1.5">
              <div className="h-4 w-14 animate-pulse rounded-full bg-slate-100" />
              <div className="h-4 w-8 animate-pulse rounded bg-slate-100" />
            </div>
          </div>
        ))}
      </div>
      <div className="hidden flex-col gap-3 p-5 lg:col-span-8 lg:flex">
        <div className="space-y-2 border-b border-slate-100 pb-4">
          <div className="h-4 w-52 animate-pulse rounded bg-slate-200" />
          <div className="h-3 w-72 animate-pulse rounded bg-slate-100" />
        </div>
        {Array.from({ length: 3 }).map((_, i) => (
          <div key={i} className="space-y-2 rounded-xl border border-slate-200 bg-slate-50/40 p-4">
            <div className="flex justify-between">
              <div className="h-3 w-28 animate-pulse rounded bg-slate-200" />
              <div className="h-4 w-16 animate-pulse rounded-full bg-slate-100" />
            </div>
            <div className="h-3 w-64 animate-pulse rounded bg-slate-200" />
            <div className="h-2.5 w-full animate-pulse rounded bg-slate-100" />
            <div className="h-2.5 w-4/5 animate-pulse rounded bg-slate-100" />
          </div>
        ))}
      </div>
    </div>
  );
}

export function ListRowsSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <div className="divide-y divide-slate-100 rounded-xl border border-slate-200 bg-white">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="flex items-center justify-between gap-3 px-4 py-3.5">
          <div className="flex-1 space-y-2">
            <div className="flex items-center gap-2">
              <div className="h-4 w-16 animate-pulse rounded-full bg-slate-200" />
              <div className="h-3 w-40 animate-pulse rounded bg-slate-200" />
            </div>
            <div className="h-2.5 w-3/4 animate-pulse rounded bg-slate-100" />
          </div>
          <div className="h-3 w-24 animate-pulse rounded bg-slate-100" />
        </div>
      ))}
    </div>
  );
}

export function RefreshingPill({ show, label = "Updating…" }: { show: boolean; label?: string }) {
  if (!show) return null;
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-teal-200 bg-teal-50 px-2.5 py-0.5 text-[10.5px] font-semibold text-[#0F766E]">
      <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-[#0F766E]" />
      {label}
    </span>
  );
}

export function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel = "Confirm",
  danger = false,
  busy = false,
  onCancel,
  onConfirm,
}: {
  open: boolean;
  title: string;
  message: string;
  confirmLabel?: string;
  danger?: boolean;
  busy?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  useBodyScrollLock(open);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-900/55 p-4" onClick={onCancel}>
      <div className="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-5 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <span className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${danger ? "bg-rose-50 text-rose-600" : "bg-amber-50 text-amber-600"}`}>
              <AlertTriangle className="h-4 w-4" />
            </span>
            <div>
              <h3 className="text-sm font-bold text-slate-900">{title}</h3>
              <p className="mt-1 text-xs leading-relaxed text-slate-600">{message}</p>
            </div>
          </div>
          <button type="button" onClick={onCancel} className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700">
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={onCancel} className="rounded-lg border border-slate-200 px-3.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50">
            Cancel
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={onConfirm}
            className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold text-white disabled:opacity-60 ${
              danger ? "bg-rose-600 hover:bg-rose-700" : "bg-[#1B365D] hover:bg-[#132846]"
            }`}
          >
            {busy ? "Working…" : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
