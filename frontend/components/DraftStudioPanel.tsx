// frontend/components/DraftStudioPanel.tsx
"use client";

import { useMemo, useState } from "react";
import {
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  Edit3,
  ExternalLink,
  Loader2,
  Maximize2,
  MessageCircle,
  RefreshCw,
  Save,
  ScanSearch,
  Search,
  Send,
  X,
  Wand2,
} from "lucide-react";
import type {
  OutreachCampaign,
  OutreachMessage,
  OutreachSequence,
} from "@/lib/v2-api";
import CopyButton from "./shell/CopyButton";
import { StatusPill } from "./shell/PagePrimitives";

function qualityBadge(score?: number, risk?: string) {
  if (score === undefined) return null;
  const cls =
    risk === "low"
      ? "bg-emerald-50 text-emerald-700 ring-emerald-600/20"
      : risk === "medium"
        ? "bg-amber-50 text-amber-800 ring-amber-600/20"
        : "bg-rose-50 text-rose-700 ring-rose-600/20";
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-bold ring-1 ring-inset tabular-nums ${cls}`}>
      {score}/100 · {risk === "low" ? "human" : `${risk} risk`}
    </span>
  );
}

export interface DraftStudioSendTarget {
  msgId: number;
  touchNumber: number;
  subject: string;
  toEmail: string;
  companyName: string;
  dryRun: boolean;
}

export default function DraftStudioPanel({
  campaign,
  campaigns,
  onSelectCampaign,
  sequences,
  selectedSeqId,
  onSelectSeqId,
  passcode,
  busy,
  aiBusyId,
  subjectPicker,
  onDismissSubjectPicker,
  onSaveDraft,
  onAiRewrite,
  onApplySubjectVariant,
  onEnrichSeq,
  onWaDraft,
  onRequestSend,
  mode = "inline",
  onExpand,
  onClose,
  seqPage = 1,
  seqPages = 1,
  seqTotal,
  onSeqPageChange,
  onSeqSearchChange,
}: {
  campaign: OutreachCampaign | null;
  campaigns?: OutreachCampaign[];
  onSelectCampaign?: (campaignId: number) => void;
  sequences: OutreachSequence[];
  selectedSeqId: number | null;
  onSelectSeqId: (id: number | null) => void;
  passcode: string;
  busy: boolean;
  aiBusyId: number | null;
  subjectPicker: { msgId: number; subjects: string[] } | null;
  onDismissSubjectPicker: () => void;
  onSaveDraft: (messageId: number, subject: string, body: string) => Promise<void>;
  onAiRewrite: (m: OutreachMessage, mode: string, extra?: { angle?: string; target_language?: string }) => Promise<void>;
  onApplySubjectVariant: (m: OutreachMessage, subject: string) => Promise<void>;
  onEnrichSeq: (seq: OutreachSequence) => Promise<void>;
  onWaDraft: (seq: OutreachSequence) => Promise<void>;
  onRequestSend: (target: DraftStudioSendTarget) => void;
  mode?: "inline" | "modal";
  onExpand?: () => void;
  onClose?: () => void;
  seqPage?: number;
  seqPages?: number;
  seqTotal?: number;
  onSeqPageChange?: (page: number) => void;
  onSeqSearchChange?: (search: string) => void;
}) {
  const [seqSearch, setSeqSearch] = useState("");
  const [touchFilter, setTouchFilter] = useState<number | "all">("all");
  const [editingMsgId, setEditingMsgId] = useState<number | null>(null);
  const [editSubject, setEditSubject] = useState("");
  const [editBody, setEditBody] = useState("");

  const filteredSequences = useMemo(() => {
    // When server-side search handler is provided, backend already filtered this page
    if (onSeqSearchChange) return sequences;
    const q = seqSearch.trim().toLowerCase();
    if (!q) return sequences;
    return sequences.filter(
      (s) =>
        s.company_name.toLowerCase().includes(q) ||
        s.country.toLowerCase().includes(q) ||
        s.recipient_email.toLowerCase().includes(q)
    );
  }, [sequences, seqSearch, onSeqSearchChange]);
  const totalCount = seqTotal ?? sequences.length;

  const selectedSeq = sequences.find((s) => s.id === selectedSeqId) || null;
  const selectedSeqIdx = filteredSequences.findIndex((s) => s.id === selectedSeqId);
  const displayedMessages = useMemo(() => {
    if (!selectedSeq?.messages) return [];
    if (touchFilter === "all") return selectedSeq.messages;
    return selectedSeq.messages.filter((m) => m.touch_number === touchFilter);
  }, [selectedSeq, touchFilter]);

  const switchSeq = (id: number) => {
    onSelectSeqId(id);
    setEditingMsgId(null);
    onDismissSubjectPicker();
  };

  return (
    <div
      className={
        mode === "modal"
          ? "flex h-dvh w-full max-w-6xl flex-col overflow-hidden bg-white shadow-2xl"
          : "flex flex-col rounded-xl border border-slate-200 bg-white shadow-xs"
      }
    >
      {/* Shared Header */}
      <div
        className={`flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-4 py-3 sm:px-5 ${
          mode === "inline" ? "rounded-t-xl" : ""
        }`}
      >
        <div className="min-w-0">
          <h2 className="truncate text-sm font-bold text-slate-900 sm:text-base">
            Draft Studio{campaign ? ` · ${campaign.name}` : ""}
          </h2>
          <p className="truncate text-xs text-slate-500">
            {totalCount} buyer(s)
            {campaign ? ` · Campaign #${campaign.id}` : ""} · Anti-spam scoring, AI rewrite toolbar, WhatsApp &amp; direct Brevo send
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-1.5">
          {mode === "inline" && campaigns && campaigns.length > 0 && onSelectCampaign ? (
            <select
              aria-label="Select campaign"
              value={campaign?.id ?? ""}
              onChange={(e) => {
                setEditingMsgId(null);
                onDismissSubjectPicker();
                onSelectCampaign(Number(e.target.value));
              }}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-700"
            >
              {campaigns.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.analytics.total_sequences} buyers)
                </option>
              ))}
            </select>
          ) : null}

          {filteredSequences.length > 1 ? (
            <div className="hidden items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-1 py-0.5 sm:flex">
              <button
                type="button"
                disabled={selectedSeqIdx <= 0}
                onClick={() => {
                  const prev = filteredSequences[Math.max(0, selectedSeqIdx - 1)];
                  if (prev) switchSeq(prev.id);
                }}
                className="rounded p-1 text-slate-600 hover:bg-white disabled:opacity-30"
                title="Previous buyer"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
              </button>
              <span className="px-1 text-[10.5px] font-semibold text-slate-600 tabular-nums">
                {selectedSeqIdx >= 0 ? selectedSeqIdx + 1 : 1}/{filteredSequences.length}
              </span>
              <button
                type="button"
                disabled={selectedSeqIdx >= filteredSequences.length - 1}
                onClick={() => {
                  const next = filteredSequences[Math.min(filteredSequences.length - 1, selectedSeqIdx + 1)];
                  if (next) switchSeq(next.id);
                }}
                className="rounded p-1 text-slate-600 hover:bg-white disabled:opacity-30"
                title="Next buyer"
              >
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : null}

          {mode === "inline" && onExpand ? (
            <button
              type="button"
              onClick={onExpand}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              title="Expand Draft Studio fullscreen"
            >
              <Maximize2 className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Expand</span>
            </button>
          ) : null}

          {mode === "modal" && onClose ? (
            <button type="button" onClick={onClose} className="rounded-lg p-1.5 hover:bg-slate-100" aria-label="Close">
              <X className="h-4.5 w-4.5" />
            </button>
          ) : null}
        </div>
      </div>

      {/* Main Split Pane */}
      <div
        className={
          mode === "modal"
            ? "grid min-h-0 flex-1 grid-cols-1 grid-rows-[200px_1fr] overflow-hidden md:grid-cols-12 md:grid-rows-1"
            : "grid grid-cols-1 md:grid-cols-12 md:items-start"
        }
      >
        {/* Left Buyer Rail */}
        <div
          className={
            mode === "modal"
              ? "flex min-h-0 flex-col overflow-hidden border-b border-slate-200 bg-slate-50 md:col-span-4 md:border-r md:border-b-0 lg:col-span-3"
              : "flex max-h-[260px] flex-col overflow-hidden border-b border-slate-200 bg-slate-50 md:sticky md:top-16 md:col-span-4 md:max-h-[calc(100dvh-5.5rem)] md:rounded-bl-xl md:border-r md:border-b-0 lg:col-span-3"
          }
        >
          <div className="shrink-0 border-b border-slate-200 bg-slate-50 p-2.5">
            <div className="relative">
              <Search className="absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input
                value={seqSearch}
                onChange={(e) => {
                  const val = e.target.value;
                  setSeqSearch(val);
                  onSeqSearchChange?.(val);
                }}
                placeholder={`Filter ${totalCount} buyers…`}
                className="w-full rounded-lg border border-slate-200 bg-white py-1.5 pr-2 pl-8 text-xs focus:border-[#0F766E] focus:outline-none"
              />
            </div>
          </div>
          <div
            className={`min-h-0 flex-1 overflow-y-auto p-2 ${
              mode === "modal" ? "overscroll-contain" : ""
            }`}
          >
            {filteredSequences.map((s) => {
              const warnCount = s.messages?.reduce((acc, m) => acc + (m.lint_warnings?.length || 0), 0) || 0;
              const active = selectedSeqId === s.id;
              return (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => switchSeq(s.id)}
                  className={`mb-1 w-full rounded-xl px-3 py-2 text-left text-xs transition-colors ${
                    active ? "bg-[#1B365D] text-white" : "hover:bg-white"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <p className="truncate font-bold">{s.company_name}</p>
                    <span
                      className={`h-2 w-2 shrink-0 rounded-full ${warnCount > 0 ? "bg-amber-400" : "bg-emerald-500"}`}
                      title={warnCount > 0 ? `${warnCount} warnings` : "Clean"}
                    />
                  </div>
                  <p className={`truncate text-[10.5px] ${active ? "text-slate-200" : "text-slate-500"}`}>
                    {s.country} · {s.recipient_email}
                  </p>
                  <div className="mt-1 flex items-center gap-1">
                    <span className={`rounded px-1.5 py-0.5 text-[9.5px] font-semibold uppercase ${active ? "bg-white/20 text-white" : "bg-slate-200 text-slate-700"}`}>
                      {s.status} · {s.current_touch}/{s.max_touches}
                    </span>
                    {s.has_enrichment ? (
                      <span className={`rounded px-1.5 py-0.5 text-[9.5px] font-semibold ${active ? "bg-teal-400/30 text-teal-100" : "bg-teal-50 text-[#0F766E]"}`}>
                        Enriched
                      </span>
                    ) : null}
                  </div>
                </button>
              );
            })}
            {!filteredSequences.length ? (
              <p className="px-2 py-6 text-center text-[11px] text-slate-400">No matching buyers.</p>
            ) : null}
          </div>
          {onSeqPageChange && seqPages > 1 ? (
            <div className="flex shrink-0 items-center justify-between border-t border-slate-200 bg-white px-2.5 py-1.5 text-[10.5px] text-slate-600">
              <button
                type="button"
                disabled={seqPage <= 1 || busy}
                onClick={() => onSeqPageChange(Math.max(1, seqPage - 1))}
                className="inline-flex items-center gap-0.5 rounded border border-slate-200 px-2 py-0.5 font-semibold hover:bg-slate-50 disabled:opacity-40"
              >
                <ChevronLeft className="h-3 w-3" /> Prev
              </button>
              <span className="font-semibold tabular-nums">
                Page {seqPage}/{seqPages} · {totalCount}
              </span>
              <button
                type="button"
                disabled={seqPage >= seqPages || busy}
                onClick={() => onSeqPageChange(Math.min(seqPages, seqPage + 1))}
                className="inline-flex items-center gap-0.5 rounded border border-slate-200 px-2 py-0.5 font-semibold hover:bg-slate-50 disabled:opacity-40"
              >
                Next <ChevronRight className="h-3 w-3" />
              </button>
            </div>
          ) : null}
        </div>

        {/* Right Full 5-Step AI Editor */}
        <div
          className={
            mode === "modal"
              ? "min-h-0 flex-1 overflow-y-auto overscroll-contain bg-slate-50/40 p-4 md:col-span-8 lg:col-span-9 sm:p-5"
              : "bg-slate-50/40 p-4 md:col-span-8 md:rounded-br-xl lg:col-span-9 sm:p-5"
          }
        >
          {selectedSeq ? (
            <div className="space-y-3.5">
              {/* Buyer Context Strip */}
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-3.5">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-bold text-slate-900">{selectedSeq.company_name}</h3>
                    <StatusPill status={selectedSeq.status} />
                  </div>
                  <p className="mt-0.5 truncate text-[11px] text-slate-600">
                    {selectedSeq.recipient_email} · {selectedSeq.country}
                    {selectedSeq.industry_sector ? ` · ${selectedSeq.industry_sector}` : ""}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <CopyButton value={selectedSeq.recipient_email} label="Copy Email" />
                  <button
                    type="button"
                    onClick={() => void onEnrichSeq(selectedSeq)}
                    disabled={busy}
                    className="inline-flex items-center gap-1 rounded-md border border-teal-200 bg-teal-50 px-2.5 py-1 text-[11px] font-semibold text-[#0F766E] hover:bg-teal-100 disabled:opacity-60"
                  >
                    <ScanSearch className="h-3 w-3" /> Research Site
                  </button>
                  {selectedSeq.whatsapp ? (
                    <button
                      type="button"
                      onClick={() => void onWaDraft(selectedSeq)}
                      className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-100"
                    >
                      <MessageCircle className="h-3 w-3" /> WA Opener
                    </button>
                  ) : null}
                  {selectedSeq.website_url ? (
                    <a
                      href={selectedSeq.website_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-blue-700 hover:bg-slate-50"
                    >
                      <ExternalLink className="h-3 w-3" /> Site
                    </a>
                  ) : null}
                </div>
              </div>

              {/* Touch Quick-Jump Pills */}
              <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5">
                {(["all", 1, 2, 3, 4, 5] as const).map((tf) => {
                  const active = touchFilter === tf;
                  if (tf !== "all" && tf > selectedSeq.max_touches) return null;
                  return (
                    <button
                      key={String(tf)}
                      type="button"
                      onClick={() => setTouchFilter(tf)}
                      className={`shrink-0 rounded-full px-3 py-1 text-[11px] font-semibold transition-colors ${
                        active ? "bg-[#0F766E] text-white" : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                      }`}
                    >
                      {tf === "all" ? `All (${selectedSeq.messages?.length || 0})` : `Touch ${tf}`}
                    </button>
                  );
                })}
              </div>

              {/* Each Touch Card */}
              {displayedMessages.map((m) => {
                const isEditing = editingMsgId === m.id;
                const editable = m.direction === "outbound" && (m.status === "draft" || m.status === "approved");
                const aiLoading = aiBusyId === m.id;

                return (
                  <div
                    key={m.id}
                    style={mode === "modal" ? { contentVisibility: "auto", containIntrinsicSize: "240px" } : undefined}
                    className={`rounded-xl border p-4 ${m.direction === "inbound" ? "border-emerald-200 bg-emerald-50/50" : "border-slate-200 bg-white"}`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-bold text-[#1B365D]">
                          {m.direction === "inbound" ? "INBOUND REPLY" : `Touch ${m.touch_number} of ${selectedSeq.max_touches}`}
                        </span>
                        {qualityBadge(m.quality?.score, m.quality?.spam_risk)}
                        {m.quality?.word_count ? <span className="text-[10.5px] text-slate-400">{m.quality.word_count}w</span> : null}
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        {m.model_used ? (
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[9.5px] text-slate-600">
                            {m.model_used}
                          </span>
                        ) : null}
                        <StatusPill status={m.status} />
                        <CopyButton
                          value={`Subject: ${m.subject}\n\n${m.body_text}`}
                          label="Copy"
                          toastMessage={`Copied Touch ${m.touch_number} draft`}
                        />
                        {editable && !isEditing ? (
                          <>
                            <button
                              type="button"
                              onClick={() => {
                                setEditingMsgId(m.id);
                                setEditSubject(m.subject);
                                setEditBody(m.body_text);
                              }}
                              className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium hover:bg-slate-50"
                            >
                              <Edit3 className="h-3 w-3" /> Edit
                            </button>
                            <button
                              type="button"
                              disabled={busy || !passcode.trim()}
                              onClick={() =>
                                onRequestSend({
                                  msgId: m.id,
                                  touchNumber: m.touch_number,
                                  subject: m.subject,
                                  toEmail: selectedSeq.recipient_email,
                                  companyName: selectedSeq.company_name,
                                  dryRun: Boolean(campaign?.dry_run),
                                })
                              }
                              title={!passcode.trim() ? "Enter password in the header to send emails" : "Send this message immediately via Brevo"}
                              className="inline-flex items-center gap-1 rounded-md bg-[#0F766E] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-[#0b5c56] disabled:cursor-not-allowed disabled:opacity-45"
                            >
                              <Send className="h-3 w-3" /> Send Now
                            </button>
                          </>
                        ) : null}
                      </div>
                    </div>

                    {m.quality?.personalization_hits?.length ? (
                      <div className="mt-2 flex flex-wrap gap-1">
                        {m.quality.personalization_hits.map((h) => (
                          <span key={h} className="rounded bg-teal-50 px-1.5 py-0.5 text-[10px] font-medium text-[#0F766E]">
                            ✓ {h}
                          </span>
                        ))}
                      </div>
                    ) : null}

                    {m.lint_warnings?.length ? (
                      <div className="mt-2 flex items-start gap-1.5 rounded-lg bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-800">
                        <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                        <span>{m.lint_warnings.join(" · ")}</span>
                      </div>
                    ) : null}

                    {isEditing ? (
                      <div className="mt-3 space-y-2 text-xs">
                        <input
                          value={editSubject}
                          onChange={(e) => setEditSubject(e.target.value)}
                          className="w-full rounded-lg border px-3 py-1.5 font-semibold"
                        />
                        <textarea
                          rows={8}
                          value={editBody}
                          onChange={(e) => setEditBody(e.target.value)}
                          className="w-full rounded-lg border px-3 py-2 font-sans text-xs leading-relaxed"
                        />
                        <div className="flex justify-end gap-2">
                          <button type="button" onClick={() => setEditingMsgId(null)} className="rounded-lg border px-3 py-1">
                            Cancel
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => {
                              void onSaveDraft(m.id, editSubject, editBody).then(() => setEditingMsgId(null));
                            }}
                            className="inline-flex items-center gap-1 rounded-lg bg-[#0F766E] px-3 py-1 font-semibold text-white"
                          >
                            <Save className="h-3 w-3" /> Save Draft
                          </button>
                        </div>
                      </div>
                    ) : (
                      <>
                        <p className="mt-2.5 text-xs font-bold text-slate-900">{m.subject}</p>
                        <p className="mt-1.5 whitespace-pre-wrap text-xs leading-relaxed text-slate-700">{m.body_text}</p>
                      </>
                    )}

                    {/* Subject Variants Picker */}
                    {subjectPicker?.msgId === m.id ? (
                      <div className="mt-3 rounded-lg border border-blue-200 bg-blue-50/50 p-3">
                        <div className="flex items-center justify-between text-[11px] font-bold text-[#1B365D]">
                          <span>Click a subject variant to apply:</span>
                          <button type="button" onClick={onDismissSubjectPicker} className="text-slate-400 hover:text-slate-700">
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </div>
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {subjectPicker.subjects.map((subj) => (
                            <button
                              key={subj}
                              type="button"
                              onClick={() => void onApplySubjectVariant(m, subj)}
                              className="rounded-lg border border-blue-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-800 hover:border-[#0F766E] hover:bg-teal-50"
                            >
                              {subj}
                            </button>
                          ))}
                        </div>
                      </div>
                    ) : null}

                    {/* AI Rewrite Toolbar */}
                    {editable && !isEditing ? (
                      <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-2.5 text-[10.5px]">
                        <span className="mr-1 inline-flex items-center gap-1 font-semibold text-slate-400">
                          {aiLoading ? <Loader2 className="h-3 w-3 animate-spin text-[#0F766E]" /> : <Wand2 className="h-3 w-3 text-[#0F766E]" />}
                          AI Rewrite:
                        </span>
                        <button
                          type="button"
                          disabled={aiLoading}
                          onClick={() => void onAiRewrite(m, "regenerate")}
                          className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-0.5 font-medium text-slate-600 hover:bg-slate-50"
                        >
                          <RefreshCw className="h-2.5 w-2.5" /> Regenerate
                        </button>
                        <button
                          type="button"
                          disabled={aiLoading}
                          onClick={() => void onAiRewrite(m, "shorter")}
                          className="rounded-md border border-slate-200 px-2 py-0.5 font-medium text-slate-600 hover:bg-slate-50"
                        >
                          Shorter
                        </button>
                        <button
                          type="button"
                          disabled={aiLoading}
                          onClick={() => void onAiRewrite(m, "casual")}
                          className="rounded-md border border-slate-200 px-2 py-0.5 font-medium text-slate-600 hover:bg-slate-50"
                        >
                          Casual
                        </button>
                        <button
                          type="button"
                          disabled={aiLoading}
                          onClick={() => void onAiRewrite(m, "subjects")}
                          className="rounded-md border border-blue-200 bg-blue-50 px-2 py-0.5 font-semibold text-blue-700 hover:bg-blue-100"
                        >
                          Subject Ideas
                        </button>
                        <button
                          type="button"
                          disabled={aiLoading}
                          onClick={() => void onAiRewrite(m, "angle", { angle: "coa_specs" })}
                          className="rounded-md border border-teal-200 bg-teal-50 px-2 py-0.5 font-medium text-[#0F766E] hover:bg-teal-100"
                        >
                          COA / Specs Angle
                        </button>
                        <button
                          type="button"
                          disabled={aiLoading}
                          onClick={() => void onAiRewrite(m, "angle", { angle: "sample_pack" })}
                          className="rounded-md border border-teal-200 bg-teal-50 px-2 py-0.5 font-medium text-[#0F766E] hover:bg-teal-100"
                        >
                          Sample Angle
                        </button>
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          ) : (
            <p className="text-xs text-slate-500">Select a buyer on the left to inspect &amp; personalize their 5-step sequence.</p>
          )}
        </div>
      </div>
    </div>
  );
}
