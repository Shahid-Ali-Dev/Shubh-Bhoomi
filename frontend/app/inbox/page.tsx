// frontend/app/inbox/page.tsx
"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowLeft,
  Clock,
  Download,
  ExternalLink,
  History,
  Inbox,
  Loader2,
  Mail,
  MessageSquareReply,
  Pause,
  Play,
  Plus,
  Search,
  ShieldBan,
  Trash2,
  Upload,
  Wand2,
  X,
} from "lucide-react";
import PasscodeInput from "@/components/PasscodeInput";
import { useProduct } from "@/components/ProductContext";
import CopyButton from "@/components/shell/CopyButton";
import {
  ConfirmDialog,
  EmptyState,
  KpiCard,
  KpiRibbon,
  KpiStripSkeleton,
  ListRowsSkeleton,
  PageHeader,
  RefreshingPill,
  SplitPaneSkeleton,
  StatusPill,
} from "@/components/shell/PagePrimitives";
import { useToast } from "@/components/shell/ToastProvider";
import { useBodyScrollLock } from "@/components/shell/useBodyScrollLock";
import { getStoredPasscode } from "@/lib/api";
import { triggerBlobDownload } from "@/lib/downloads";
import {
  type GlobalEventItem,
  type OutreachSequence,
  type ReplyTriageResult,
  bulkSuppressionApi,
  classifyReplyApi,
  createSuppressionApi,
  deleteSuppressionApi,
  fetchGlobalEvents,
  fetchInboxThreads,
  fetchSuppression,
  pauseSequenceApi,
  resumeSequenceApi,
  simulateDemoReply,
} from "@/lib/v2-api";

const STATUS_TABS = [
  { id: "", label: "All" },
  { id: "replied", label: "Replied" },
  { id: "waiting_gap", label: "Waiting Gap" },
  { id: "scheduled", label: "Scheduled" },
  { id: "draft", label: "Draft" },
  { id: "paused", label: "Paused" },
  { id: "completed_no_reply", label: "Done 5/5" },
  { id: "unsubscribed", label: "Unsub" },
  { id: "bounced", label: "Bounced" },
];

function relTime(iso?: string | null): string {
  if (!iso) return "";
  const ms = Date.now() - new Date(iso).getTime();
  const min = Math.floor(ms / 60000);
  if (min < 1) return "just now";
  if (min < 60) return `${min}m ago`;
  const hr = Math.floor(min / 60);
  if (hr < 24) return `${hr}h ago`;
  const days = Math.floor(hr / 24);
  return `${days}d ago`;
}

export default function InboxHistoryPage() {
  const { notify } = useToast();
  const { activeHsCode, hydrated } = useProduct();
  const [scopeAllHs, setScopeAllHs] = useState(false);
  const [tab, setTab] = useState<"threads" | "timeline" | "suppression">("threads");
  const [passcode, setPasscode] = useState("");

  // Threads state
  const [threads, setThreads] = useState<OutreachSequence[]>([]);
  const [statusCounts, setStatusCounts] = useState<Record<string, number>>({});
  const [facets, setFacets] = useState<{ countries: string[]; campaigns: { id: number; name: string }[] }>({
    countries: [],
    campaigns: [],
  });
  const [filterStatus, setFilterStatus] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [campaignId, setCampaignId] = useState("");
  const [country, setCountry] = useState("");
  const [onlyWarnings, setOnlyWarnings] = useState(false);
  const [sortBy, setSortBy] = useState("updated_at");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [mobileShowDetail, setMobileShowDetail] = useState(false);
  const [showCancelled, setShowCancelled] = useState(false);
  const [loadingThreads, setLoadingThreads] = useState(true);

  // AI Reply Triage
  const [triageBusy, setTriageBusy] = useState(false);
  const [triageMap, setTriageMap] = useState<Record<number, ReplyTriageResult>>({});

  // Timeline state
  const [events, setEvents] = useState<GlobalEventItem[]>([]);
  const [eventTypes, setEventTypes] = useState<string[]>([]);
  const [eventFilter, setEventFilter] = useState("");
  const [eventSearch, setEventSearch] = useState("");
  const [loadingEvents, setLoadingEvents] = useState(false);

  // Suppression state
  const [suppression, setSuppression] = useState<
    { id: number; entry_type?: string; value: string; reason: string; source_detail?: string; created_at: string | null }[]
  >([]);
  const [supSearch, setSupSearch] = useState("");
  const [supType, setSupType] = useState("");
  const [addSupOpen, setAddSupOpen] = useState(false);
  const [newSupValue, setNewSupValue] = useState("");
  const [newSupReason, setNewSupReason] = useState("manual");
  const [bulkSupOpen, setBulkSupOpen] = useState(false);
  const [bulkText, setBulkText] = useState("");
  const [removeSupId, setRemoveSupId] = useState<{ id: number; value: string } | null>(null);
  useBodyScrollLock(Boolean(addSupOpen || bulkSupOpen));

  useEffect(() => {
    const t = window.setTimeout(() => setPasscode(getStoredPasscode()), 0);
    return () => window.clearTimeout(t);
  }, []);

  useEffect(() => {
    const t = window.setTimeout(() => setSearch(searchInput.trim()), 250);
    return () => window.clearTimeout(t);
  }, [searchInput]);

  const loadThreads = useCallback(async () => {
    if (!hydrated) return;
    setLoadingThreads(true);
    try {
      const [tRes, sRes] = await Promise.all([
        fetchInboxThreads({
          hs_code: scopeAllHs ? undefined : activeHsCode,
          filter_status: filterStatus || undefined,
          search: search || undefined,
          campaign_id: campaignId || undefined,
          country: country || undefined,
          has_warnings: onlyWarnings ? true : undefined,
          sort_by: sortBy,
        }),
        fetchSuppression(),
      ]);
      setThreads(tRes.items);
      setStatusCounts(tRes.status_counts || {});
      setFacets(tRes.facets || { countries: [], campaigns: [] });
      setSuppression(sRes.items);
      if (tRes.items.length > 0 && !tRes.items.some((x) => x.id === selectedId)) {
        setSelectedId(tRes.items[0].id);
      } else if (tRes.items.length === 0) {
        setSelectedId(null);
      }
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not load inbox.", "error");
    } finally {
      setLoadingThreads(false);
    }
  }, [hydrated, scopeAllHs, activeHsCode, filterStatus, search, campaignId, country, onlyWarnings, sortBy, selectedId, notify]);

  const loadEvents = useCallback(async () => {
    setLoadingEvents(true);
    try {
      const res = await fetchGlobalEvents({
        event_type: eventFilter || undefined,
        search: eventSearch || undefined,
      });
      setEvents(res.items);
      setEventTypes(res.event_types);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not load activity timeline.", "error");
    } finally {
      setLoadingEvents(false);
    }
  }, [eventFilter, eventSearch, notify]);

  useEffect(() => {
    const t = window.setTimeout(() => void loadThreads(), 0);
    return () => window.clearTimeout(t);
  }, [loadThreads]);

  useEffect(() => {
    if (tab !== "timeline") return;
    const t = window.setTimeout(() => void loadEvents(), 0);
    return () => window.clearTimeout(t);
  }, [tab, loadEvents]);

  const activeThread = useMemo(
    () => threads.find((t) => t.id === selectedId) || null,
    [threads, selectedId]
  );

  const filteredSuppression = useMemo(() => {
    const q = supSearch.trim().toLowerCase();
    return suppression.filter((s) => {
      if (supType && s.entry_type !== supType) return false;
      if (q && !`${s.value} ${s.reason} ${s.source_detail || ""}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [suppression, supSearch, supType]);

  const handleSimReply = async (seqId: number, optOut = false) => {
    try {
      const body = optOut
        ? "Please unsubscribe and remove me from your list."
        : "Thanks — please share your COA and CFR quote for 20ft FCL.";
      const res = await simulateDemoReply(seqId, body, passcode);
      notify(`Simulated reply → ${res.status} (opt-out=${res.opt_out_detected})`, "success");
      await loadThreads();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Simulation failed — check passcode.", "error");
    }
  };

  const handlePauseResume = async (seq: OutreachSequence) => {
    try {
      if (seq.status === "paused") {
        await resumeSequenceApi(seq.id, passcode);
        notify(`Resumed sequence for ${seq.company_name}.`, "success");
      } else {
        await pauseSequenceApi(seq.id, passcode);
        notify(`Paused sequence for ${seq.company_name}.`, "info");
      }
      await loadThreads();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Action failed — check passcode.", "error");
    }
  };

  const handleClassifyReply = async (seqId: number) => {
    setTriageBusy(true);
    try {
      const res = await classifyReplyApi(seqId, passcode);
      setTriageMap((prev) => ({ ...prev, [seqId]: res }));
      notify(`Classified as "${res.intent}" (${Math.round(res.confidence * 100)}%)`, "success");
    } catch (err) {
      notify(err instanceof Error ? err.message : "AI triage failed — check passcode.", "error");
    } finally {
      setTriageBusy(false);
    }
  };

  const handleAddSuppression = async (e: React.FormEvent) => {
    e.preventDefault();
    const val = newSupValue.trim().toLowerCase();
    if (!val) return;
    try {
      await createSuppressionApi(
        { entry_type: val.includes("@") ? "email" : "domain", value: val, reason: newSupReason },
        passcode
      );
      setNewSupValue("");
      setAddSupOpen(false);
      notify(`Added ${val} to suppression list.`, "success");
      await loadThreads();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Failed to add entry.", "error");
    }
  };

  const handleBulkSuppression = async (e: React.FormEvent) => {
    e.preventDefault();
    const list = bulkText
      .split(/[\n,;]+/)
      .map((x) => x.trim())
      .filter((x) => x.length >= 3);
    if (!list.length) return;
    try {
      const res = await bulkSuppressionApi(list, "manual_bulk", passcode);
      setBulkText("");
      setBulkSupOpen(false);
      notify(`Suppressed ${res.added} entry/entries.`, "success");
      await loadThreads();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Bulk import failed.", "error");
    }
  };

  const handleExportEventsCsv = () => {
    const header = ["Time", "Event", "Company", "Country", "Email", "Campaign", "Touch", "Detail"];
    const rows = events.map((e) =>
      [e.created_at || "", e.event_type, e.company_name, e.country, e.email, e.campaign_name, e.touch_number, e.detail]
        .map((c) => `"${String(c).replace(/"/g, '""')}"`)
        .join(",")
    );
    triggerBlobDownload([header.join(","), ...rows].join("\n"), "outreach_event_timeline.csv", "text/csv;charset=utf-8;");
    notify("Exported event timeline CSV.", "success");
  };

  const handleExportSupCsv = () => {
    const header = ["Type", "Value", "Reason", "Detail", "Created At"];
    const rows = filteredSuppression.map((s) =>
      [s.entry_type || "email", s.value, s.reason, s.source_detail || "", s.created_at || ""]
        .map((c) => `"${String(c).replace(/"/g, '""')}"`)
        .join(",")
    );
    triggerBlobDownload([header.join(","), ...rows].join("\n"), "suppression_list.csv", "text/csv;charset=utf-8;");
    notify("Exported suppression list CSV.", "success");
  };

  const visibleMessages = useMemo(() => {
    if (!activeThread?.messages) return [];
    return showCancelled ? activeThread.messages : activeThread.messages.filter((m) => m.status !== "cancelled");
  }, [activeThread, showCancelled]);

  const cancelledCount = useMemo(
    () => (activeThread?.messages || []).filter((m) => m.status === "cancelled").length,
    [activeThread]
  );

  const activeCount = (statusCounts.scheduled || 0) + (statusCounts.waiting_gap || 0);
  const repliedCount = statusCounts.replied || 0;
  const totalCount = statusCounts.all || 0;

  return (
    <main className="mx-auto max-w-7xl space-y-5 px-3.5 py-5 sm:px-6 lg:px-8">
      <PageHeader
        icon={Inbox}
        title="Inbox, History & Suppression"
        subtitle="Split-pane thread viewer, AI reply triage & drafting, global event audit trail, and suppression manager."
        actions={<PasscodeInput value={passcode} onChange={setPasscode} placeholder="Passcode" />}
      />

      {/* KPI Strip */}
      {loadingThreads && threads.length === 0 && totalCount === 0 ? (
        <KpiStripSkeleton count={5} />
      ) : (
        <KpiRibbon count={5}>
          <KpiCard label="Total Threads" value={totalCount} sub={scopeAllHs ? "All campaigns" : `HS ${activeHsCode}`} icon={Mail} tone="navy" onClick={() => { setTab("threads"); setFilterStatus(""); }} />
          <KpiCard label="Active / Waiting" value={activeCount} sub="Follow-ups queued" icon={Clock} tone="blue" onClick={() => { setTab("threads"); setFilterStatus("waiting_gap"); }} />
          <KpiCard label="Replied" value={repliedCount} sub={totalCount ? `${Math.round((repliedCount / totalCount) * 100)}% rate` : "0%"} icon={MessageSquareReply} tone="emerald" onClick={() => { setTab("threads"); setFilterStatus("replied"); }} />
          <KpiCard label="Done 5/5" value={statusCounts.completed_no_reply || 0} sub="Auto-stopped" icon={History} tone="teal" onClick={() => { setTab("threads"); setFilterStatus("completed_no_reply"); }} />
          <KpiCard label="Suppressed" value={suppression.length} sub="Blocked list" icon={ShieldBan} tone="rose" onClick={() => setTab("suppression")} />
        </KpiRibbon>
      )}

      {/* Main Workspace Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-1.5 shadow-2xs">
        <div className="flex flex-wrap items-center gap-1.5">
        {[
          { id: "threads" as const, label: `Conversations (${loadingThreads && totalCount === 0 ? "…" : totalCount})`, icon: Mail },
          { id: "timeline" as const, label: "Activity Timeline", icon: History },
          { id: "suppression" as const, label: `Suppression List (${loadingThreads && suppression.length === 0 ? "…" : suppression.length})`, icon: ShieldBan },
        ].map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => setTab(id)}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
              tab === id ? "bg-[#1B365D] text-white shadow-2xs" : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <Icon className="h-3.5 w-3.5" />
            {label}
          </button>
        ))}
        </div>
        <div className="flex items-center gap-2">
          <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-[11px] font-semibold">
            <button
              type="button"
              onClick={() => setScopeAllHs(false)}
              className={`rounded-md px-2.5 py-1 transition ${!scopeAllHs ? "bg-[#0F766E] text-white" : "text-slate-600 hover:text-slate-900"}`}
            >
              HS {activeHsCode}
            </button>
            <button
              type="button"
              onClick={() => setScopeAllHs(true)}
              className={`rounded-md px-2.5 py-1 transition ${scopeAllHs ? "bg-[#0F766E] text-white" : "text-slate-600 hover:text-slate-900"}`}
            >
              All HS
            </button>
          </div>
          <RefreshingPill show={(loadingThreads && threads.length > 0) || (tab === "timeline" && loadingEvents && events.length > 0)} />
        </div>
      </div>

      {/* TAB 1: SPLIT-PANE CONVERSATIONS */}
      {tab === "threads" ? (
        <div className="space-y-3">
          {/* Status Pills */}
          <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
            {STATUS_TABS.map((st) => {
              const cnt = st.id === "" ? statusCounts.all || 0 : statusCounts[st.id] || 0;
              const active = filterStatus === st.id;
              return (
                <button
                  key={st.id || "all"}
                  type="button"
                  onClick={() => setFilterStatus(st.id)}
                  className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1 text-[11px] font-semibold transition whitespace-nowrap ${
                    active
                      ? "bg-[#0F766E] text-white"
                      : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                  }`}
                >
                  {st.label}
                  <span className={`rounded-full px-1.5 text-[9.5px] tabular-nums ${active ? "bg-white/25 text-white" : "bg-slate-100 text-slate-500"}`}>
                    {cnt}
                  </span>
                </button>
              );
            })}
          </div>

          {/* Search & Multi-Facet Filter Bar */}
          <div className="flex flex-col gap-2 rounded-xl border border-slate-200 bg-white p-3 lg:flex-row lg:items-center">
            <div className="relative flex-1">
              <Search className="absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="Search company, email, subject, message body…"
                className="w-full rounded-lg border border-slate-200 py-2 pr-3 pl-9 text-xs focus:border-[#0F766E] focus:outline-none"
              />
            </div>
            <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center">
              <select value={campaignId} onChange={(e) => setCampaignId(e.target.value)} className="rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs">
                <option value="">All campaigns</option>
                {facets.campaigns.map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </select>
              <select value={country} onChange={(e) => setCountry(e.target.value)} className="rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs">
                <option value="">All countries</option>
                {facets.countries.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
              <select value={sortBy} onChange={(e) => setSortBy(e.target.value)} className="rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs">
                <option value="updated_at">Sort: Recent</option>
                <option value="next_send">Sort: Next Send</option>
                <option value="company">Sort: Company A–Z</option>
                <option value="touch">Sort: Touch #</option>
              </select>
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-2 text-xs text-slate-700">
                <input type="checkbox" checked={onlyWarnings} onChange={(e) => setOnlyWarnings(e.target.checked)} className="accent-amber-600" />
                Warnings
              </label>
            </div>
          </div>

          {/* Split Pane */}
          {loadingThreads && threads.length === 0 ? (
            <SplitPaneSkeleton />
          ) : threads.length === 0 ? (
            <EmptyState
              icon={Inbox}
              title="No conversations match these filters"
              description="Enroll buyers from the Outreach tab or clear filters above to inspect historical sequences."
            />
          ) : (
            <div className={`grid min-h-[540px] grid-cols-1 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xs transition-opacity lg:grid-cols-12 ${loadingThreads ? "opacity-65" : "opacity-100"}`}>
              {/* Left Thread List */}
              <div className={`max-h-[680px] overflow-y-auto overscroll-contain border-r border-slate-200 bg-slate-50/70 lg:col-span-4 ${mobileShowDetail ? "hidden lg:block" : "block"}`}>
                {threads.map((t) => {
                  const active = t.id === selectedId;
                  const lastMsg = t.messages?.[t.messages.length - 1];
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => { setSelectedId(t.id); setMobileShowDetail(true); }}
                      className={`w-full border-b border-slate-100 px-4 py-3 text-left transition ${
                        active ? "bg-white shadow-[inset_3px_0_0_#0F766E]" : "hover:bg-white/80"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <p className="truncate text-xs font-bold text-slate-900">{t.company_name}</p>
                        <span className="shrink-0 text-[10px] text-slate-400">{relTime(t.updated_at || t.last_sent_at)}</span>
                      </div>
                      <p className="truncate text-[10.5px] text-slate-500">{t.recipient_email} · {t.country}</p>
                      {lastMsg ? (
                        <p className="mt-1 truncate text-[11px] text-slate-600">{lastMsg.subject}</p>
                      ) : null}
                      <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                        <StatusPill status={t.status} className="text-[9.5px]" />
                        <span className="rounded bg-slate-200/70 px-1.5 py-0 text-[9.5px] font-semibold text-slate-700">
                          T{t.current_touch}/{t.max_touches}
                        </span>
                        {t.has_inbound ? (
                          <span className="rounded bg-emerald-100 px-1.5 py-0 text-[9.5px] font-bold text-emerald-800">Reply</span>
                        ) : null}
                      </div>
                    </button>
                  );
                })}
              </div>

              {/* Right Conversation Thread */}
              <div className={`flex max-h-[680px] flex-col lg:col-span-8 ${mobileShowDetail ? "block" : "hidden lg:flex"}`}>
                {activeThread ? (
                  <>
                    {/* Thread Header */}
                    <div className="border-b border-slate-200 bg-white px-4 py-3.5 sm:px-5">
                      <button
                        type="button"
                        onClick={() => setMobileShowDetail(false)}
                        className="mb-2 inline-flex items-center gap-1 text-[11px] font-semibold text-[#0F766E] lg:hidden"
                      >
                        <ArrowLeft className="h-3.5 w-3.5" /> Back to Threads
                      </button>
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <h2 className="text-sm font-bold text-slate-900">{activeThread.company_name}</h2>
                            <StatusPill status={activeThread.status} />
                            {activeThread.ml_tier ? (
                              <span className="rounded-full bg-teal-50 px-2 py-0.5 text-[10px] font-bold text-[#0F766E]">Tier {activeThread.ml_tier}</span>
                            ) : null}
                          </div>
                          <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-600">
                            <span>{activeThread.recipient_email}</span>
                            <CopyButton value={activeThread.recipient_email} iconOnly title="Copy email" />
                            <span>· {activeThread.country}</span>
                            {activeThread.campaign_name ? <span>· {activeThread.campaign_name}</span> : null}
                          </div>
                          <p className="mt-1 text-[11px] font-medium text-teal-700">
                            Touch {activeThread.current_touch}/{activeThread.max_touches}
                            {activeThread.next_send_at ? ` · Next send: ${new Date(activeThread.next_send_at).toLocaleString()}` : ""}
                            {activeThread.stop_reason ? ` · ${activeThread.stop_reason}` : ""}
                          </p>
                        </div>

                        <div className="flex flex-wrap items-center gap-1.5">
                          {activeThread.website_url ? (
                            <a href={activeThread.website_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-[11px] font-medium text-blue-700 hover:bg-slate-50">
                              <ExternalLink className="h-3 w-3" /> Site
                            </a>
                          ) : null}
                          {["scheduled", "waiting_gap", "paused"].includes(activeThread.status) ? (
                            <button
                              type="button"
                              onClick={() => void handlePauseResume(activeThread)}
                              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-50"
                            >
                              {activeThread.status === "paused" ? <Play className="h-3 w-3" /> : <Pause className="h-3 w-3" />}
                              {activeThread.status === "paused" ? "Resume" : "Pause"}
                            </button>
                          ) : null}
                          {["scheduled", "waiting_gap"].includes(activeThread.status) ? (
                            <>
                              <button
                                type="button"
                                onClick={() => void handleSimReply(activeThread.id, false)}
                                className="inline-flex items-center gap-1 rounded-lg bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100"
                              >
                                <MessageSquareReply className="h-3 w-3" /> Sim Reply
                              </button>
                              <button
                                type="button"
                                onClick={() => void handleSimReply(activeThread.id, true)}
                                className="rounded-lg bg-rose-50 px-2.5 py-1 text-[11px] font-semibold text-rose-800 hover:bg-rose-100"
                              >
                                Sim Opt-Out
                              </button>
                            </>
                          ) : null}
                        </div>
                      </div>
                    </div>

                    {/* AI Reply Triage Strip (when inbound reply exists) */}
                    {activeThread.has_inbound ? (
                      <div className="border-b border-emerald-200 bg-emerald-50/70 px-4 py-3 sm:px-5">
                        {triageMap[activeThread.id] ? (
                          <div className="space-y-2 text-xs">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="inline-flex items-center gap-1.5 font-bold text-emerald-900">
                                <Wand2 className="h-3.5 w-3.5 text-[#0F766E]" />
                                AI Intent: <span className="rounded bg-white px-1.5 py-0.5 uppercase text-[#0F766E]">{triageMap[activeThread.id].intent.replace(/_/g, " ")}</span>
                                <span className="text-[10.5px] font-normal text-emerald-800">({Math.round(triageMap[activeThread.id].confidence * 100)}%)</span>
                              </span>
                              <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-700">
                                Move CRM → {triageMap[activeThread.id].recommended_crm_stage}
                              </span>
                            </div>
                            <p className="text-[11px] text-emerald-900">{triageMap[activeThread.id].summary}</p>
                            <div className="rounded-lg border border-emerald-200 bg-white p-3">
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-bold text-slate-800">{triageMap[activeThread.id].suggested_subject}</span>
                                <CopyButton value={`Subject: ${triageMap[activeThread.id].suggested_subject}\n\n${triageMap[activeThread.id].suggested_reply}`} label="Copy Reply" />
                              </div>
                              <p className="mt-1.5 whitespace-pre-wrap text-[11px] leading-relaxed text-slate-700">{triageMap[activeThread.id].suggested_reply}</p>
                            </div>
                          </div>
                        ) : (
                          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                            <span className="font-semibold text-emerald-900">Inbound reply detected — run AI triage to classify intent &amp; draft a response.</span>
                            <button
                              type="button"
                              disabled={triageBusy}
                              onClick={() => void handleClassifyReply(activeThread.id)}
                              className="inline-flex items-center gap-1 rounded-lg bg-[#0F766E] px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-[#0b5c56] disabled:opacity-60"
                            >
                              {triageBusy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Wand2 className="h-3 w-3" />}
                              Classify &amp; Draft Reply
                            </button>
                          </div>
                        )}
                      </div>
                    ) : null}

                    {/* Messages List */}
                    <div className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain bg-slate-50/40 p-4 sm:p-5">
                      {visibleMessages.map((m) => (
                        <div
                          key={m.id}
                          className={`rounded-xl border p-4 text-xs shadow-2xs ${
                            m.direction === "inbound"
                              ? "border-emerald-300 bg-emerald-50/70"
                              : m.status === "cancelled"
                                ? "border-slate-200 bg-slate-100/70 opacity-60"
                                : "border-slate-200 bg-white"
                          }`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2 text-[10.5px] text-slate-500">
                            <span className="font-bold uppercase tracking-wide text-[#1B365D]">
                              {m.direction === "inbound" ? "INBOUND REPLY" : `Touch ${m.touch_number} (${m.provider})`}
                            </span>
                            <div className="flex items-center gap-1.5">
                              {m.sent_at ? <span>{new Date(m.sent_at).toLocaleString()}</span> : null}
                              <StatusPill status={m.status} className="text-[9.5px]" />
                              <CopyButton value={`Subject: ${m.subject}\n\n${m.body_text}`} iconOnly title="Copy message" />
                            </div>
                          </div>
                          <p className="mt-2 font-bold text-slate-900">{m.subject}</p>
                          <p className="mt-1.5 whitespace-pre-wrap leading-relaxed text-slate-700">{m.body_text}</p>
                        </div>
                      ))}

                      {cancelledCount > 0 ? (
                        <button
                          type="button"
                          onClick={() => setShowCancelled((v) => !v)}
                          className="w-full rounded-lg border border-dashed border-slate-300 py-2 text-[11px] font-medium text-slate-500 hover:bg-white"
                        >
                          {showCancelled ? "Hide" : "Show"} {cancelledCount} auto-cancelled future touch(es)
                        </button>
                      ) : null}
                    </div>
                  </>
                ) : (
                  <div className="flex flex-1 items-center justify-center p-10 text-xs text-slate-400">
                    Select a thread on the left to inspect conversation details.
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      ) : null}

      {/* TAB 2: GLOBAL ACTIVITY TIMELINE */}
      {tab === "timeline" ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3">
            <div className="relative min-w-[200px] flex-1">
              <Search className="absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input
                value={eventSearch}
                onChange={(e) => setEventSearch(e.target.value)}
                placeholder="Search event detail or type…"
                className="w-full rounded-lg border border-slate-200 py-2 pr-3 pl-9 text-xs"
              />
            </div>
            <select value={eventFilter} onChange={(e) => setEventFilter(e.target.value)} className="rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs">
              <option value="">All event types</option>
              {eventTypes.map((et) => (
                <option key={et} value={et}>{et}</option>
              ))}
            </select>
            <button type="button" onClick={handleExportEventsCsv} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50">
              <Download className="h-3.5 w-3.5" /> Export CSV
            </button>
          </div>

          {loadingEvents && events.length === 0 ? (
            <ListRowsSkeleton rows={6} />
          ) : (
          <div className={`overflow-hidden rounded-xl border border-slate-200 bg-white transition-opacity ${loadingEvents ? "opacity-65" : "opacity-100"}`}>
            {events.length === 0 ? (
              <p className="p-8 text-center text-xs text-slate-500">No outreach events recorded yet.</p>
            ) : (
              <div className="divide-y divide-slate-100">
                {events.map((ev) => (
                  <div key={ev.id} className="flex flex-col gap-1 px-4 py-3 text-xs sm:flex-row sm:items-center sm:justify-between">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <StatusPill status={ev.event_type} className="text-[9.5px]" />
                        <span className="font-bold text-slate-900">{ev.company_name}</span>
                        <span className="text-[11px] text-slate-500">{ev.campaign_name}{ev.touch_number ? ` · T${ev.touch_number}` : ""}</span>
                      </div>
                      <p className="mt-0.5 text-[11px] text-slate-600">{ev.detail}</p>
                    </div>
                    <span className="shrink-0 text-[10.5px] text-slate-400 tabular-nums">
                      {ev.created_at ? new Date(ev.created_at).toLocaleString() : ""}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
          )}
        </div>
      ) : null}

      {/* TAB 3: SUPPRESSION MANAGER */}
      {tab === "suppression" ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3">
            <div className="relative min-w-[200px] flex-1">
              <Search className="absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input value={supSearch} onChange={(e) => setSupSearch(e.target.value)} placeholder="Search suppressed email or domain…" className="w-full rounded-lg border border-slate-200 py-2 pr-3 pl-9 text-xs" />
            </div>
            <select value={supType} onChange={(e) => setSupType(e.target.value)} className="rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs">
              <option value="">All types</option>
              <option value="email">Emails</option>
              <option value="domain">Domains</option>
            </select>
            <button type="button" onClick={() => setAddSupOpen(true)} className="inline-flex items-center gap-1 rounded-lg bg-[#1B365D] px-3 py-2 text-xs font-semibold text-white">
              <Plus className="h-3.5 w-3.5" /> Add
            </button>
            <button type="button" onClick={() => setBulkSupOpen(true)} className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50">
              <Upload className="h-3.5 w-3.5" /> Bulk Paste
            </button>
            <button type="button" onClick={handleExportSupCsv} className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50">
              <Download className="h-3.5 w-3.5" /> CSV
            </button>
          </div>

          {loadingThreads && suppression.length === 0 ? (
            <ListRowsSkeleton rows={4} />
          ) : (
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
            {filteredSuppression.length === 0 ? (
              <p className="p-8 text-center text-xs text-slate-500">No suppressed emails or domains.</p>
            ) : (
              <div className="divide-y divide-slate-100">
                {filteredSuppression.map((s) => (
                  <div key={s.id} className="flex items-center justify-between gap-2 px-4 py-3 text-xs">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[9.5px] font-bold uppercase text-slate-600">{s.entry_type || "email"}</span>
                        <span className="font-mono font-semibold text-slate-900">{s.value}</span>
                        <CopyButton value={s.value} iconOnly />
                      </div>
                      <p className="mt-0.5 text-[11px] text-slate-500">
                        Reason: {s.reason}{s.source_detail ? ` · ${s.source_detail}` : ""}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => setRemoveSupId({ id: s.id, value: s.value })}
                      className="rounded-lg border border-rose-200 p-1.5 text-rose-600 hover:bg-rose-50"
                      title="Remove from suppression"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
          )}
        </div>
      ) : null}

      {/* Add Suppression Modal */}
      {addSupOpen ? (
        <div className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-900/50 p-4" onClick={() => setAddSupOpen(false)}>
          <form onSubmit={handleAddSuppression} className="w-full max-w-sm space-y-3 rounded-2xl border bg-white p-5 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900">Add to Suppression List</h3>
              <button type="button" onClick={() => setAddSupOpen(false)} className="rounded p-1 hover:bg-slate-100"><X className="h-4 w-4" /></button>
            </div>
            <input required value={newSupValue} onChange={(e) => setNewSupValue(e.target.value)} placeholder="email@domain.com or domain.com" className="w-full rounded-lg border px-3 py-2 text-xs" />
            <input value={newSupReason} onChange={(e) => setNewSupReason(e.target.value)} placeholder="Reason (e.g. unsubscribed, competitor)" className="w-full rounded-lg border px-3 py-2 text-xs" />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setAddSupOpen(false)} className="rounded-lg border px-3 py-1.5 text-xs">Cancel</button>
              <button type="submit" className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white">Suppress</button>
            </div>
          </form>
        </div>
      ) : null}

      {/* Bulk Suppression Modal */}
      {bulkSupOpen ? (
        <div className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-900/50 p-4" onClick={() => setBulkSupOpen(false)}>
          <form onSubmit={handleBulkSuppression} className="w-full max-w-md space-y-3 rounded-2xl border bg-white p-5 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900">Bulk Suppress Emails / Domains</h3>
              <button type="button" onClick={() => setBulkSupOpen(false)} className="rounded p-1 hover:bg-slate-100"><X className="h-4 w-4" /></button>
            </div>
            <textarea rows={6} required value={bulkText} onChange={(e) => setBulkText(e.target.value)} placeholder={"One email or domain per line\nexample.com\nspam@test.com"} className="w-full rounded-lg border px-3 py-2 font-mono text-xs" />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setBulkSupOpen(false)} className="rounded-lg border px-3 py-1.5 text-xs">Cancel</button>
              <button type="submit" className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white">Import List</button>
            </div>
          </form>
        </div>
      ) : null}

      <ConfirmDialog
        open={Boolean(removeSupId)}
        title={`Remove "${removeSupId?.value || ""}"?`}
        message="This email/domain will become eligible for outreach sequences again."
        confirmLabel="Remove"
        danger
        onCancel={() => setRemoveSupId(null)}
        onConfirm={async () => {
          if (!removeSupId) return;
          const target = removeSupId;
          setRemoveSupId(null);
          try {
            await deleteSuppressionApi(target.id, passcode);
            notify(`Removed ${target.value}`, "success");
            await loadThreads();
          } catch (err) {
            notify(err instanceof Error ? err.message : "Removal failed — check passcode.", "error");
          }
        }}
      />
    </main>
  );
}
