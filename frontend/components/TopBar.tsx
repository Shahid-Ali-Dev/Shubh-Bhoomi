// frontend/components/TopBar.tsx
"use client";

import { useEffect, useRef, useState } from "react";
import Image from "next/image";
import {
  ChevronDown,
  Download,
  ExternalLink,
  FileCode2,
  FileSpreadsheet,
  FileText,
  Printer,
  RefreshCw,
  SlidersHorizontal,
  Table2,
} from "lucide-react";
import type { BackendStatus } from "@/lib/types";
import AiMascot from "./AiMascot";

export type DashboardExportFormat =
  | "xlsx"
  | "buyers_csv"
  | "markets_csv"
  | "report_md"
  | "snapshot_json"
  | "print_pdf";

interface TopBarProps {
  activeProduct: string;
  lastUpdated: string;
  sheetUrl: string;
  refreshing: boolean;
  exporting: boolean;
  hasSnapshot: boolean;
  backendStatus: BackendStatus;
  onRetryBackend: () => void;
  onReloadSnapshot: () => void;
  onExport: (format: DashboardExportFormat) => void;
  onOpenChat: () => void;
  onOpenUpdateDialog: () => void;
}

export default function TopBar({
  activeProduct,
  lastUpdated,
  sheetUrl,
  refreshing,
  exporting,
  hasSnapshot,
  backendStatus,
  onRetryBackend,
  onReloadSnapshot,
  onExport,
  onOpenChat,
  onOpenUpdateDialog,
}: TopBarProps) {
  // Format long product strings cleanly for header badges (full text stays in title tooltip)
  const formatShortProduct = (raw: string): string => {
    const fallback = "HS 281511 · Caustic Soda";
    if (!raw) return fallback;
    const stripped = raw.replace(/\s*\([^)]*\)/g, "").replace(/\s*—\s*/g, " · ").trim();
    const parts = stripped.split("·").map((p) => p.trim()).filter(Boolean);
    if (parts.length >= 2) {
      const shortName = parts[1].split(/\s+/).slice(0, 3).join(" ");
      return `${parts[0]} · ${shortName}`;
    }
    return stripped.length > 26 ? `${stripped.slice(0, 26).trim()}…` : stripped;
  };
  const shortProduct = formatShortProduct(activeProduct);
  const fullProductTitle = activeProduct || "HS 281511 — Solid Caustic Soda Flakes";

  const [exportMenuOpen, setExportMenuOpen] = useState(false);
  const desktopExportRef = useRef<HTMLDivElement | null>(null);
  const mobileExportRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!exportMenuOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        desktopExportRef.current?.contains(target) ||
        mobileExportRef.current?.contains(target)
      ) {
        return;
      }
      setExportMenuOpen(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setExportMenuOpen(false);
    };
    window.addEventListener("mousedown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("mousedown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [exportMenuOpen]);

  const exportItems: Array<{
    id: DashboardExportFormat;
    label: string;
    sub: string;
    icon: typeof FileSpreadsheet;
    requiresSnapshot?: boolean;
  }> = [
    {
      id: "xlsx",
      label: "Excel Workbook (.xlsx)",
      sub: "5-tab styled workbook via backend",
      icon: FileSpreadsheet,
    },
    {
      id: "report_md",
      label: "Executive Brief (.md)",
      sub: "Instant Markdown summary report",
      icon: FileText,
      requiresSnapshot: true,
    },
    {
      id: "buyers_csv",
      label: "Verified Buyers (.csv)",
      sub: "Includes contacts & CRM stages",
      icon: Table2,
      requiresSnapshot: true,
    },
    {
      id: "markets_csv",
      label: "Target Markets (.csv)",
      sub: "UN Comtrade values & shares",
      icon: Table2,
      requiresSnapshot: true,
    },
    {
      id: "snapshot_json",
      label: "Full Data (.json)",
      sub: "Structured JSON for CRM / APIs",
      icon: FileCode2,
      requiresSnapshot: true,
    },
    {
      id: "print_pdf",
      label: "Print / Save as PDF",
      sub: "Clean executive print layout",
      icon: Printer,
      requiresSnapshot: true,
    },
  ];

  const exportDropdown = exportMenuOpen ? (
    <div
      role="menu"
      className="absolute right-0 z-50 mt-1.5 w-64 overflow-hidden rounded-xl border border-slate-200 bg-white py-1.5 shadow-xl"
    >
      <div className="border-b border-slate-100 px-3 py-1.5 text-[10.5px] font-semibold uppercase tracking-wide text-slate-400">
        Download Intelligence
      </div>
      {exportItems.map((item) => {
        const Icon = item.icon;
        const disabled =
          (item.id === "xlsx" && exporting) ||
          (item.requiresSnapshot && !hasSnapshot);
        return (
          <button
            key={item.id}
            type="button"
            role="menuitem"
            disabled={disabled}
            onClick={() => {
              setExportMenuOpen(false);
              onExport(item.id);
            }}
            className="flex w-full items-start gap-2.5 px-3 py-2 text-left transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-45"
          >
            <Icon className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#1B365D]" />
            <div className="min-w-0">
              <p className="text-xs font-semibold text-slate-800">{item.label}</p>
              <p className="text-[10.5px] text-slate-500">{item.sub}</p>
            </div>
          </button>
        );
      })}
    </div>
  ) : null;
  const statusPill = (
    <button
      type="button"
      onClick={backendStatus === "sleeping" ? onRetryBackend : undefined}
      title={
        backendStatus === "ready"
          ? "Live API backend online (AI Copilot, AI Refresh, & Pipeline ready)"
          : backendStatus === "checking"
            ? "Waking backend API..."
            : "Backend offline — click to wake / retry"
      }
      className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2 py-0.5 text-[10.5px] font-semibold transition whitespace-nowrap ${
        backendStatus === "ready"
          ? "bg-emerald-50 text-emerald-700 ring-1 ring-inset ring-emerald-600/20"
          : backendStatus === "checking"
            ? "bg-amber-50 text-amber-700 ring-1 ring-inset ring-amber-600/20"
            : "cursor-pointer bg-slate-100 text-slate-600 ring-1 ring-inset ring-slate-300/60 hover:bg-slate-200"
      }`}
    >
      <span
        className={`h-1.5 w-1.5 rounded-full ${
          backendStatus === "ready"
            ? "bg-emerald-500"
            : backendStatus === "checking"
              ? "animate-pulse bg-amber-500"
              : "bg-slate-400"
        }`}
      />
      <span>
        {backendStatus === "ready"
          ? "API Online"
          : backendStatus === "checking"
            ? "Waking"
            : "Offline · Wake"}
      </span>
    </button>
  );

  const renderUtilityGroup = (containerRef: React.RefObject<HTMLDivElement | null>) => (
    <div ref={containerRef} className="relative shrink-0">
      <div className="inline-flex items-center divide-x divide-slate-200 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-2xs">
        <button
          type="button"
          onClick={onReloadSnapshot}
          disabled={refreshing}
          title="Reload saved Google Sheet snapshot (zero LLM/search calls)"
          className="inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-60"
        >
          <RefreshCw className={`h-3.5 w-3.5 text-slate-600 ${refreshing ? "animate-spin" : ""}`} />
          <span className="hidden xl:inline">Reload</span>
        </button>

        {sheetUrl ? (
          <a
            href={sheetUrl}
            target="_blank"
            rel="noopener noreferrer"
            title="Open live Google Sheet"
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-medium text-[#0F766E] transition hover:bg-teal-50/70 whitespace-nowrap"
          >
            <ExternalLink className="h-3.5 w-3.5 shrink-0" />
            <span className="hidden sm:inline">Sheet</span>
          </a>
        ) : null}

        <button
          type="button"
          onClick={() => setExportMenuOpen((v) => !v)}
          aria-expanded={exportMenuOpen}
          aria-haspopup="menu"
          title="Download data (Excel, CSV, Markdown, JSON, PDF)"
          className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
        >
          <Download className="h-3.5 w-3.5 text-[#1B365D]" />
          <span className="hidden xl:inline">{exporting ? "Exporting..." : "Export"}</span>
          <ChevronDown className="h-3 w-3 text-slate-400" />
        </button>
      </div>
      {exportDropdown}
    </div>
  );

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/95 backdrop-blur-md">
      <div className="mx-auto max-w-7xl px-3.5 py-2.5 sm:px-6 lg:px-8">
        {/* Single Primary Row */}
        <div className="flex items-center justify-between gap-2.5">
          {/* Brand + Product Context */}
          <div className="flex min-w-0 flex-1 items-center gap-2.5 sm:gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-white p-1 shadow-xs sm:h-10 sm:w-10">
              <Image
                src="/shubh-bhoomi-logo.png"
                alt="Shubh Bhoomi"
                width={36}
                height={36}
                className="h-full w-full object-contain"
              />
            </div>

            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <h1 className="shrink-0 text-sm font-bold tracking-tight text-slate-900 sm:text-base whitespace-nowrap">
                  Shubh Bhoomi <span className="hidden font-semibold text-slate-500 xl:inline">Trade Intel</span>
                </h1>
                <span
                  title={fullProductTitle}
                  className="hidden shrink-0 rounded-full border border-[#0F766E]/25 bg-teal-50 px-2.5 py-0.5 text-[11px] font-medium text-[#0F766E] whitespace-nowrap md:inline-flex"
                >
                  {shortProduct}
                </span>
                <div className="hidden sm:inline-flex">{statusPill}</div>
              </div>
              <p className="hidden truncate text-[11px] text-slate-500 sm:block">
                {lastUpdated
                  ? `Synced from Google Sheets: ${lastUpdated}`
                  : "Read-only dashboard synced with Google Sheets (zero API calls on open)"}
              </p>
            </div>
          </div>

          {/* Right Action Cluster — stays strictly on 1 line */}
          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            <div className="hidden sm:block">{renderUtilityGroup(desktopExportRef)}</div>

            <button
              type="button"
              onClick={onOpenChat}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-teal-700/20 bg-teal-50 px-2.5 py-1.5 text-xs font-semibold text-[#0F766E] shadow-2xs transition hover:bg-teal-100/80 whitespace-nowrap"
            >
              <AiMascot
                size="xs"
                mood={
                  backendStatus === "ready"
                    ? "online"
                    : backendStatus === "checking"
                      ? "thinking"
                      : "offline"
                }
              />
              <span>Ask AI</span>
            </button>

            <button
              type="button"
              onClick={onOpenUpdateDialog}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-[#1B365D] px-2.5 py-1.5 text-xs font-semibold text-white shadow-xs transition hover:bg-[#132846] whitespace-nowrap sm:px-3.5 sm:py-2"
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
              <span className="sm:hidden">Update</span>
              <span className="hidden sm:inline lg:hidden">Configure</span>
              <span className="hidden lg:inline">Configure &amp; Update</span>
            </button>
          </div>
        </div>

        {/* Clean Mobile Sub-Bar (< sm) */}
        <div className="mt-2 flex items-center justify-between gap-2 border-t border-slate-100 pt-2 sm:hidden">
          <div className="flex min-w-0 items-center gap-1.5">
            <span
              title={fullProductTitle}
              className="truncate rounded-full border border-[#0F766E]/25 bg-teal-50 px-2 py-0.5 text-[10.5px] font-medium text-[#0F766E]"
            >
              {shortProduct}
            </span>
            {statusPill}
          </div>
          {renderUtilityGroup(mobileExportRef)}
        </div>
      </div>
    </header>
  );
}
