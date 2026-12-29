// frontend/app/outreach/page.tsx
"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Edit3,
  ExternalLink,
  Loader2,
  Mail,
  MessageCircle,
  MessageSquareReply,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Save,
  ScanSearch,
  Search,
  Send,
  Settings2,
  ShieldAlert,
  Trash2,
  Wand2,
  X,
} from "lucide-react";
import PasscodeInput from "@/components/PasscodeInput";
import CopyButton from "@/components/shell/CopyButton";
import {
  ConfirmDialog,
  EmptyState,
  KpiCard,
  KpiStripSkeleton,
  ListRowsSkeleton,
  PageHeader,
  RefreshingPill,
  StatusPill,
} from "@/components/shell/PagePrimitives";
import { useToast } from "@/components/shell/ToastProvider";
import { useBodyScrollLock } from "@/components/shell/useBodyScrollLock";
import { getStoredPasscode } from "@/lib/api";
import {
  type OutreachCampaign,
  type OutreachMessage,
  type OutreachSequence,
  type SenderProfileData,
  approveCampaign,
  createCampaign,
  deleteCampaignApi,
  enrichBuyerApi,
  enrollCampaign,
  fetchCampaignSequences,
  fetchCampaigns,
  fetchSenderProfile,
  fetchWhatsappDraftApi,
  pauseCampaignApi,
  regenerateDraftMessageApi,
  resumeCampaignApi,
  triggerSchedulerTick,
  updateDraftMessageApi,
  updateSenderProfile,
} from "@/lib/v2-api";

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
      {score}/100 · {risk === "low" ? "Human" : risk === "medium" ? "Check" : "Spam Risk"}
    </span>
  );
}

export default function OutreachPage() {
  const { notify } = useToast();
  const [campaigns, setCampaigns] = useState<OutreachCampaign[]>([]);
  const [loading, setLoading] = useState(true);
  const [passcode, setPasscode] = useState("");
  const [busy, setBusy] = useState(false);

  // New Campaign Modal
  const [newOpen, setNewOpen] = useState(false);
  const [name, setName] = useState("HS 281511 Africa Q1 Outreach");
  const [hsCode, setHsCode] = useState("281511");
  const [tone, setTone] = useState("direct_peer");
  const [language, setLanguage] = useState("en");
  const [minGap, setMinGap] = useState(2);
  const [maxGap, setMaxGap] = useState(3);
  const [dailyCap, setDailyCap] = useState(25);
  const [dryRun, setDryRun] = useState(true);
  const [useLlm, setUseLlm] = useState(true);

  // Sender Profile Modal
  const [senderOpen, setSenderOpen] = useState(false);
  const [sender, setSender] = useState<SenderProfileData | null>(null);

  // Delete Confirm
  const [deleteTarget, setDeleteTarget] = useState<OutreachCampaign | null>(null);

  // Draft Review Studio Drawer
  const [reviewOpen, setReviewOpen] = useState(false);
  const [reviewTitle, setReviewTitle] = useState("");
  const [reviewCampaignId, setReviewCampaignId] = useState<number | null>(null);
  const [sequences, setSequences] = useState<OutreachSequence[]>([]);
  const [seqSearch, setSeqSearch] = useState("");
  const [selectedSeqId, setSelectedSeqId] = useState<number | null>(null);
  const [touchFilter, setTouchFilter] = useState<number | "all">("all");
  const [editingMsgId, setEditingMsgId] = useState<number | null>(null);
  const [editSubject, setEditSubject] = useState("");
  const [editBody, setEditBody] = useState("");
  const [aiBusyId, setAiBusyId] = useState<number | null>(null);
  const [subjectPicker, setSubjectPicker] = useState<{ msgId: number; subjects: string[] } | null>(null);
  const [waModal, setWaModal] = useState<{ company: string; whatsapp_number: string; message: string; wa_url: string } | null>(null);

  // Lock background page scroll while any outreach modal/drawer is open
  useBodyScrollLock(Boolean(reviewOpen || newOpen || senderOpen || waModal));

  useEffect(() => {
    const t = window.setTimeout(() => setPasscode(getStoredPasscode()), 0);
    return () => window.clearTimeout(t);
  }, []);

  const load = useCallback(async () => {
    try {
      const res = await fetchCampaigns();
      setCampaigns(res.items);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not load campaigns.", "error");
    } finally {
      setLoading(false);
    }
  }, [notify]);

  useEffect(() => {
    const t = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(t);
  }, [load]);

  const totals = useMemo(() => {
    return campaigns.reduce(
      (acc, c) => {
        acc.active += c.status === "active" ? 1 : 0;
        acc.enrolled += c.analytics.total_sequences;
        acc.sent += c.analytics.emails_sent;
        acc.replied += c.analytics.replied_sequences;
        acc.drafts += c.analytics.by_status?.draft || 0;
        acc.issues += c.analytics.bounced_sequences + c.analytics.unsubscribed_sequences;
        return acc;
      },
      { active: 0, enrolled: 0, sent: 0, replied: 0, drafts: 0, issues: 0 }
    );
  }, [campaigns]);

  const replyRate = totals.enrolled ? ((totals.replied / totals.enrolled) * 100).toFixed(1) : "0.0";

  const openSenderModal = async () => {
    try {
      const prof = await fetchSenderProfile();
      setSender(prof);
      setSenderOpen(true);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Failed to load sender profile.", "error");
    }
  };

  const saveSender = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!sender) return;
    setBusy(true);
    try {
      await updateSenderProfile(sender, passcode);
      notify("Sender identity & credibility details saved — future drafts will use them!", "success");
      setSenderOpen(false);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Failed to save sender profile.", "error");
    } finally {
      setBusy(false);
    }
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await createCampaign(
        {
          name,
          hs_code: hsCode,
          tone,
          language,
          max_touches: 5,
          min_business_days: minGap,
          max_business_days: Math.max(minGap, maxGap),
          daily_send_cap: dailyCap,
          per_domain_daily_cap: 2,
          dry_run: dryRun,
        },
        passcode
      );
      setNewOpen(false);
      notify(`Created "${res.name}" — next click "Enroll & Draft" to generate personalized emails.`, "success");
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Create failed.", "error");
    } finally {
      setBusy(false);
    }
  };

  const handleAction = async (label: string, fn: () => Promise<string>) => {
    setBusy(true);
    try {
      const text = await fn();
      notify(text, "success");
      await load();
    } catch (err) {
      notify(err instanceof Error ? err.message : `${label} failed.`, "error");
    } finally {
      setBusy(false);
    }
  };

  const openDraftReview = async (camp: OutreachCampaign) => {
    setBusy(true);
    try {
      const res = await fetchCampaignSequences(camp.id);
      setReviewCampaignId(camp.id);
      setReviewTitle(camp.name);
      setSequences(res.items);
      setSelectedSeqId(res.items[0]?.id ?? null);
      setSeqSearch("");
      setEditingMsgId(null);
      setSubjectPicker(null);
      setReviewOpen(true);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not load campaign drafts.", "error");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveDraft = async (messageId: number) => {
    setBusy(true);
    try {
      const res = await updateDraftMessageApi(messageId, editSubject, editBody, passcode);
      setSequences((prev) =>
        prev.map((seq) => ({
          ...seq,
          messages: seq.messages?.map((m) =>
            m.id === messageId
              ? { ...m, subject: res.subject, body_text: editBody, lint_warnings: res.lint_warnings, quality: res.quality }
              : m
          ),
        }))
      );
      setEditingMsgId(null);
      notify(
        res.lint_warnings.length
          ? `Saved with ${res.lint_warnings.length} anti-spam warning(s).`
          : `Saved cleanly (${res.quality?.score ?? 90}/100)!`,
        res.lint_warnings.length ? "warning" : "success"
      );
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not save draft.", "error");
    } finally {
      setBusy(false);
    }
  };

  const handleAiRewrite = async (
    m: OutreachMessage,
    mode: string,
    extra: { angle?: string; target_language?: string } = {}
  ) => {
    setAiBusyId(m.id);
    try {
      const res = await regenerateDraftMessageApi(
        m.id,
        { mode, apply: mode !== "subjects", ...extra },
        passcode
      );
      if (mode === "subjects" && res.subjects) {
        setSubjectPicker({ msgId: m.id, subjects: res.subjects });
        notify("Generated subject variants — click one to apply!", "info");
      } else if (res.body_text) {
        setSequences((prev) =>
          prev.map((seq) => ({
            ...seq,
            messages: seq.messages?.map((x) =>
              x.id === m.id
                ? {
                    ...x,
                    subject: res.subject || x.subject,
                    body_text: res.body_text || x.body_text,
                    model_used: res.model_used,
                    lint_warnings: res.lint_warnings || [],
                    quality: res.quality,
                  }
                : x
            ),
          }))
        );
        notify(`Rewrote Touch ${m.touch_number} (${mode}) via ${res.model_used}`, "success");
      }
    } catch (err) {
      notify(err instanceof Error ? err.message : "AI rewrite failed — check passcode.", "error");
    } finally {
      setAiBusyId(null);
    }
  };

  const applySubjectVariant = async (msg: OutreachMessage, subj: string) => {
    setAiBusyId(msg.id);
    try {
      const res = await updateDraftMessageApi(msg.id, subj, msg.body_text, passcode);
      setSequences((prev) =>
        prev.map((seq) => ({
          ...seq,
          messages: seq.messages?.map((x) =>
            x.id === msg.id ? { ...x, subject: res.subject, lint_warnings: res.lint_warnings, quality: res.quality } : x
          ),
        }))
      );
      setSubjectPicker(null);
      notify("Updated subject line!", "success");
    } catch (err) {
      notify(err instanceof Error ? err.message : "Failed to update subject.", "error");
    } finally {
      setAiBusyId(null);
    }
  };

  const handleEnrichSeq = async (seq: OutreachSequence) => {
    setBusy(true);
    try {
      const res = await enrichBuyerApi(seq.buyer_id, passcode, true);
      setSequences((prev) =>
        prev.map((s) => (s.id === seq.id ? { ...s, has_enrichment: true } : s))
      );
      notify(
        res.enrichment.fetched_live
          ? `Researched ${seq.company_name} live — now click Regenerate on Touch 1 to inject fresh hooks!`
          : `Built brief for ${seq.company_name} from metadata.`,
        "success"
      );
    } catch (err) {
      notify(err instanceof Error ? err.message : "Enrichment failed.", "error");
    } finally {
      setBusy(false);
    }
  };

  const handleWaDraft = async (seq: OutreachSequence) => {
    try {
      const res = await fetchWhatsappDraftApi(seq.buyer_id);
      setWaModal({ company: seq.company_name, ...res });
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not generate WhatsApp draft.", "error");
    }
  };

  const filteredSequences = useMemo(() => {
    const q = seqSearch.trim().toLowerCase();
    if (!q) return sequences;
    return sequences.filter(
      (s) =>
        s.company_name.toLowerCase().includes(q) ||
        s.recipient_email.toLowerCase().includes(q) ||
        s.country.toLowerCase().includes(q)
    );
  }, [sequences, seqSearch]);

  const selectedSeq = sequences.find((s) => s.id === selectedSeqId) || null;
  const selectedSeqIdx = useMemo(
    () => filteredSequences.findIndex((s) => s.id === selectedSeqId),
    [filteredSequences, selectedSeqId]
  );
  const displayedMessages = useMemo(() => {
    if (!selectedSeq?.messages) return [];
    if (touchFilter === "all") return selectedSeq.messages;
    return selectedSeq.messages.filter((m) => m.touch_number === touchFilter);
  }, [selectedSeq, touchFilter]);

  return (
    <main className="mx-auto max-w-7xl space-y-5 px-3.5 py-5 sm:px-6 lg:px-8">
      <PageHeader
        icon={Mail}
        title="Outreach Studio & 5-Step Sequencer"
        subtitle="Person-aware, industry-grounded emails with anti-spam scoring, AI rewrites, WhatsApp openers & auto-stop on reply."
        actions={
          <>
            <PasscodeInput value={passcode} onChange={setPasscode} placeholder="Passcode" />
            <button
              type="button"
              onClick={() => void openSenderModal()}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <Settings2 className="h-3.5 w-3.5" /> Sender
            </button>
            <button
              type="button"
              onClick={() => setNewOpen(true)}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-[#1B365D] px-3 py-2 text-xs font-semibold text-white hover:bg-[#132846]"
            >
              <Plus className="h-3.5 w-3.5" /> New Campaign
            </button>
            <button
              type="button"
              onClick={() =>
                void handleAction("Scheduler tick", async () => {
                  const res = await triggerSchedulerTick(passcode);
                  return `Tick complete: ${res.sent} sent · ${res.stopped} stopped · ${res.deferred} deferred · ${res.failed} failed.`;
                })
              }
              disabled={busy}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-[#0F766E] px-3 py-2 text-xs font-semibold text-white hover:bg-[#0b5c56] disabled:opacity-60"
            >
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
              Run Tick
            </button>
          </>
        }
      />

      {/* KPI Strip */}
      {loading && campaigns.length === 0 ? (
        <KpiStripSkeleton count={5} />
      ) : (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
          <KpiCard label="Active Campaigns" value={totals.active} sub={`${campaigns.length} total`} icon={Play} tone="navy" />
          <KpiCard label="Pending Drafts" value={totals.drafts} sub="Ready to review" icon={Edit3} tone="amber" />
          <KpiCard label="Emails Sent" value={totals.sent} sub={`${totals.enrolled} enrolled buyers`} icon={Send} tone="blue" />
          <KpiCard label="Replies" value={totals.replied} sub={`${replyRate}% reply rate`} icon={MessageSquareReply} tone="emerald" />
          <KpiCard label="Bounced / Unsub" value={totals.issues} sub="Auto-suppressed" icon={ShieldAlert} tone="rose" />
        </div>
      )}

      {/* AI Draft Mode Toggle */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs">
        <label className="inline-flex cursor-pointer items-center gap-2 text-slate-700">
          <input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} className="accent-[#0F766E]" />
          <Wand2 className="h-3.5 w-3.5 text-[#0F766E]" />
          <span>Use Gemini / Groq AI when enrolling buyers (auto-falls back to person-aware industry templates)</span>
        </label>
        <div className="flex items-center gap-2">
          <RefreshingPill show={loading && campaigns.length > 0} />
          <button
            type="button"
            onClick={() => void openSenderModal()}
            className="text-[11px] font-semibold text-[#0F766E] hover:underline"
          >
            Customize signature, MOQ &amp; WhatsApp →
          </button>
        </div>
      </div>

      {/* Campaign Cards */}
      {loading && campaigns.length === 0 ? (
        <ListRowsSkeleton rows={3} />
      ) : campaigns.length === 0 ? (
        <EmptyState
          icon={Mail}
          title="No outreach campaigns yet"
          description="Create your first 5-step sequence with safe DRY RUN mode, human-sounding personalization, and automatic stop-on-reply protection."
          action={
            <button
              type="button"
              onClick={() => setNewOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#1B365D] px-4 py-2 text-xs font-semibold text-white"
            >
              <Plus className="h-3.5 w-3.5" /> Create First Campaign
            </button>
          }
        />
      ) : (
        <div className="space-y-4">
          {campaigns.map((c) => {
            const totalSeq = Math.max(1, c.analytics.total_sequences);
            const draftPct = ((c.analytics.by_status?.draft || 0) / totalSeq) * 100;
            const activePct = (((c.analytics.by_status?.scheduled || 0) + (c.analytics.by_status?.waiting_gap || 0)) / totalSeq) * 100;
            const replyPct = (c.analytics.replied_sequences / totalSeq) * 100;
            const donePct = (c.analytics.completed_no_reply / totalSeq) * 100;

            return (
              <div key={c.id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs transition hover:border-slate-300 sm:p-5">
                <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-sm font-bold text-slate-900">{c.name}</h2>
                      <StatusPill status={c.status} />
                      {c.dry_run ? (
                        <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-bold text-amber-700 ring-1 ring-amber-200">DRY RUN SAFE</span>
                      ) : (
                        <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-bold text-emerald-700 ring-1 ring-emerald-200">BREVO LIVE</span>
                      )}
                    </div>
                    <p className="mt-1 text-[11px] text-slate-500">
                      HS {c.hs_code} · {c.max_touches}-step · Gap {c.min_business_days}–{c.max_business_days} biz days · Cap {c.daily_send_cap}/day
                    </p>
                  </div>

                  <div className="flex flex-wrap gap-1.5">
                    <button
                      type="button"
                      onClick={() => void openDraftReview(c)}
                      disabled={busy || c.analytics.total_sequences === 0}
                      className="inline-flex items-center gap-1 rounded-lg border border-[#0F766E]/30 bg-teal-50 px-3 py-1.5 text-xs font-semibold text-[#0F766E] hover:bg-teal-100 disabled:opacity-45"
                    >
                      <Edit3 className="h-3.5 w-3.5" />
                      Draft Studio ({c.analytics.total_sequences * c.max_touches})
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        void handleAction("Enroll", async () => {
                          const res = await enrollCampaign(c.id, passcode, useLlm);
                          return `Enrolled ${res.enrolled} clean buyer(s) (${res.skipped.length} skipped as dup/foreign/invalid). Open Draft Studio to inspect!`;
                        })
                      }
                      disabled={busy}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
                    >
                      <Play className="h-3.5 w-3.5" /> Enroll &amp; Draft
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        void handleAction("Approve", async () => {
                          const res = await approveCampaign(c.id, passcode);
                          return `Approved ${res.approved_count} buyer sequence(s). Click "Run Tick" to dispatch due Touch 1 emails.`;
                        })
                      }
                      disabled={busy}
                      className="inline-flex items-center gap-1 rounded-lg bg-[#1B365D] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#132846] disabled:opacity-60"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" /> Approve All
                    </button>
                    {c.status === "paused" ? (
                      <button
                        type="button"
                        onClick={() => void handleAction("Resume", async () => { await resumeCampaignApi(c.id, passcode); return `Resumed "${c.name}".`; })}
                        className="rounded-lg border border-emerald-200 p-1.5 text-emerald-700 hover:bg-emerald-50"
                        title="Resume"
                      >
                        <Play className="h-3.5 w-3.5" />
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() => void handleAction("Pause", async () => { await pauseCampaignApi(c.id, passcode); return `Paused "${c.name}".`; })}
                        className="rounded-lg border border-amber-200 p-1.5 text-amber-700 hover:bg-amber-50"
                        title="Pause"
                      >
                        <Pause className="h-3.5 w-3.5" />
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => setDeleteTarget(c)}
                      className="rounded-lg border border-rose-200 p-1.5 text-rose-600 hover:bg-rose-50"
                      title="Delete campaign"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                {/* Visual Pipeline Progress Bar */}
                {c.analytics.total_sequences > 0 ? (
                  <div className="mt-4">
                    <div className="flex h-2 w-full overflow-hidden rounded-full bg-slate-100">
                      <div className="bg-emerald-500 transition-all" style={{ width: `${replyPct}%` }} title="Replied" />
                      <div className="bg-blue-500 transition-all" style={{ width: `${activePct}%` }} title="Scheduled / Waiting Gap" />
                      <div className="bg-amber-400 transition-all" style={{ width: `${draftPct}%` }} title="Draft" />
                      <div className="bg-slate-400 transition-all" style={{ width: `${donePct}%` }} title="Completed 5/5" />
                    </div>
                  </div>
                ) : null}

                <div className="mt-3 grid grid-cols-3 gap-2 text-center sm:grid-cols-6">
                  {[
                    ["Enrolled", c.analytics.total_sequences, "text-slate-900"],
                    ["Draft", c.analytics.by_status?.draft || 0, "text-amber-700"],
                    ["Sent", c.analytics.emails_sent, "text-blue-700"],
                    ["Replied", c.analytics.replied_sequences, "text-emerald-700"],
                    ["Done 5/5", c.analytics.completed_no_reply, "text-slate-700"],
                    ["Reply %", `${c.analytics.reply_rate_pct}%`, "text-[#0F766E]"],
                  ].map(([lbl, val, cls]) => (
                    <div key={String(lbl)} className="rounded-lg bg-slate-50 px-2 py-2">
                      <p className="text-[10px] font-medium text-slate-500">{lbl}</p>
                      <p className={`text-sm font-bold tabular-nums ${cls}`}>{val}</p>
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* New Campaign Modal */}
      {newOpen ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4" onClick={() => setNewOpen(false)}>
          <form onSubmit={handleCreate} className="w-full max-w-lg space-y-4 rounded-2xl border bg-white p-5 shadow-2xl sm:p-6" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between border-b pb-3">
              <div>
                <h2 className="text-base font-bold text-slate-900">Create Outreach Campaign</h2>
                <p className="text-xs text-slate-500">Auto-skips noise domains, foreign-phone leads, invalid MX &amp; suppressed emails.</p>
              </div>
              <button type="button" onClick={() => setNewOpen(false)} className="rounded p-1 hover:bg-slate-100"><X className="h-4 w-4" /></button>
            </div>
            <div className="space-y-3 text-xs">
              <div>
                <label className="mb-1 block font-semibold text-slate-700">Campaign Name</label>
                <input value={name} onChange={(e) => setName(e.target.value)} required className="w-full rounded-lg border px-3 py-2" />
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block font-semibold text-slate-700">Product / HS Code</label>
                  <select value={hsCode} onChange={(e) => setHsCode(e.target.value)} className="w-full rounded-lg border px-2.5 py-2">
                    <option value="281511">HS 281511 · Caustic Soda</option>
                    <option value="2840">HS 2840 · Borax</option>
                    <option value="130120">HS 130120 · Gum Arabic</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-semibold text-slate-700">Voice / Tone</label>
                  <select value={tone} onChange={(e) => setTone(e.target.value)} className="w-full rounded-lg border px-2.5 py-2">
                    <option value="direct_peer">Direct Peer (Human, Short)</option>
                    <option value="formal_procurement">Formal Procurement</option>
                    <option value="concise_executive">Concise Executive</option>
                    <option value="friendly_export">Friendly Export</option>
                  </select>
                </div>
              </div>
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="mb-1 block font-semibold text-slate-700">Min Gap (d)</label>
                  <input type="number" min={1} max={10} value={minGap} onChange={(e) => setMinGap(Number(e.target.value))} className="w-full rounded-lg border px-2.5 py-2" />
                </div>
                <div>
                  <label className="mb-1 block font-semibold text-slate-700">Max Gap (d)</label>
                  <input type="number" min={1} max={14} value={maxGap} onChange={(e) => setMaxGap(Number(e.target.value))} className="w-full rounded-lg border px-2.5 py-2" />
                </div>
                <div>
                  <label className="mb-1 block font-semibold text-slate-700">Daily Cap</label>
                  <input type="number" min={1} max={300} value={dailyCap} onChange={(e) => setDailyCap(Number(e.target.value))} className="w-full rounded-lg border px-2.5 py-2" />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-semibold text-slate-700">Language</label>
                  <select value={language} onChange={(e) => setLanguage(e.target.value)} className="w-full rounded-lg border px-2.5 py-2">
                    <option value="en">English (en)</option>
                    <option value="fr">French (fr)</option>
                    <option value="pt">Portuguese (pt)</option>
                    <option value="ar">Arabic (ar)</option>
                  </select>
                </div>
                <label className="flex cursor-pointer items-center gap-2 self-end rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 font-medium text-amber-800">
                  <input type="checkbox" checked={dryRun} onChange={(e) => setDryRun(e.target.checked)} />
                  Safe DRY RUN mode
                </label>
              </div>
            </div>
            <div className="flex justify-end gap-2 border-t pt-3">
              <button type="button" onClick={() => setNewOpen(false)} className="rounded-lg border px-4 py-2 text-xs font-medium">Cancel</button>
              <button type="submit" disabled={busy} className="rounded-lg bg-[#1B365D] px-4 py-2 text-xs font-semibold text-white">Create Campaign</button>
            </div>
          </form>
        </div>
      ) : null}

      {/* Extended Sender Profile Modal */}
      {senderOpen && sender ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4" onClick={() => setSenderOpen(false)}>
          <form onSubmit={saveSender} className="max-h-[90dvh] w-full max-w-2xl space-y-4 overflow-y-auto overscroll-contain rounded-2xl border bg-white p-5 shadow-2xl sm:p-6" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between border-b pb-3">
              <div>
                <h2 className="text-base font-bold text-slate-900">Sender Credibility &amp; Compliance Profile</h2>
                <p className="text-xs text-slate-500">These details make outreach emails sound like a real export manager — not spam.</p>
              </div>
              <button type="button" onClick={() => setSenderOpen(false)} className="rounded p-1 hover:bg-slate-100"><X className="h-4 w-4" /></button>
            </div>
            <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-2">
              <label className="block"><span className="font-semibold">Company Name</span><input value={sender.company_name} onChange={(e) => setSender({ ...sender, company_name: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
              <label className="block"><span className="font-semibold">Sender Name</span><input value={sender.sender_name} onChange={(e) => setSender({ ...sender, sender_name: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
              <label className="block"><span className="font-semibold">Title / Role</span><input value={sender.sender_title || ""} onChange={(e) => setSender({ ...sender, sender_title: e.target.value })} placeholder="e.g., Export Manager" className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
              <label className="block"><span className="font-semibold">Sender Email</span><input value={sender.sender_email} onChange={(e) => setSender({ ...sender, sender_email: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
              <label className="block"><span className="font-semibold">WhatsApp / Phone</span><input value={sender.phone_whatsapp || ""} onChange={(e) => setSender({ ...sender, phone_whatsapp: e.target.value })} placeholder="+91 98..." className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
              <label className="block"><span className="font-semibold">Website URL</span><input value={sender.website_url || ""} onChange={(e) => setSender({ ...sender, website_url: e.target.value })} placeholder="https://..." className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
              <label className="block"><span className="font-semibold">Ports of Loading</span><input value={sender.ports_of_loading} onChange={(e) => setSender({ ...sender, ports_of_loading: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
              <label className="block"><span className="font-semibold">MOQ</span><input value={sender.moq || ""} onChange={(e) => setSender({ ...sender, moq: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
              <label className="block"><span className="font-semibold">Typical Lead Time</span><input value={sender.lead_time || ""} onChange={(e) => setSender({ ...sender, lead_time: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
              <label className="block"><span className="font-semibold">Payment Terms</span><input value={sender.payment_terms || ""} onChange={(e) => setSender({ ...sender, payment_terms: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
            </div>
            <label className="block text-xs"><span className="font-semibold">Sample Policy</span><input value={sender.sample_policy || ""} onChange={(e) => setSender({ ...sender, sample_policy: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
            <label className="block text-xs"><span className="font-semibold">Physical Postal Address (CAN-SPAM footer)</span><input value={sender.physical_address} onChange={(e) => setSender({ ...sender, physical_address: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
            <label className="block text-xs"><span className="font-semibold">Custom Signature (leave default to auto-compose from fields above)</span><textarea rows={3} value={sender.signature} onChange={(e) => setSender({ ...sender, signature: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
            <div className="flex justify-end gap-2 border-t pt-3">
              <button type="button" onClick={() => setSenderOpen(false)} className="rounded-lg border px-4 py-2 text-xs">Cancel</button>
              <button type="submit" disabled={busy} className="rounded-lg bg-[#0F766E] px-4 py-2 text-xs font-semibold text-white">Save Profile</button>
            </div>
          </form>
        </div>
      ) : null}

      {/* Draft Studio & AI Rewrite Drawer */}
      {reviewOpen ? (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/55" onClick={() => setReviewOpen(false)}>
          <div className="flex h-dvh w-full max-w-6xl flex-col overflow-hidden bg-white shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex shrink-0 items-center justify-between gap-2 border-b border-slate-200 bg-white px-4 py-3 sm:px-5">
              <div className="min-w-0">
                <h2 className="truncate text-base font-bold text-slate-900">Draft Studio · {reviewTitle}</h2>
                <p className="truncate text-xs text-slate-500">
                  {sequences.length} buyer(s) · Campaign #{reviewCampaignId} · Anti-spam scoring, AI rewrite toolbar &amp; WhatsApp
                </p>
              </div>
              <div className="flex shrink-0 items-center gap-1.5">
                {filteredSequences.length > 1 ? (
                  <div className="hidden items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-1 py-0.5 sm:flex">
                    <button
                      type="button"
                      disabled={selectedSeqIdx <= 0}
                      onClick={() => {
                        const prev = filteredSequences[Math.max(0, selectedSeqIdx - 1)];
                        if (prev) { setSelectedSeqId(prev.id); setEditingMsgId(null); setSubjectPicker(null); }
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
                        if (next) { setSelectedSeqId(next.id); setEditingMsgId(null); setSubjectPicker(null); }
                      }}
                      className="rounded p-1 text-slate-600 hover:bg-white disabled:opacity-30"
                      title="Next buyer"
                    >
                      <ChevronRight className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ) : null}
                <button type="button" onClick={() => setReviewOpen(false)} className="rounded-lg p-1.5 hover:bg-slate-100"><X className="h-4.5 w-4.5" /></button>
              </div>
            </div>

            <div className="grid min-h-0 flex-1 grid-cols-1 grid-rows-[200px_1fr] overflow-hidden md:grid-cols-12 md:grid-rows-1">
              {/* Left Buyer Rail (explicitly constrained & independently scrollable) */}
              <div className="flex min-h-0 flex-col overflow-hidden border-b border-slate-200 bg-slate-50 md:col-span-4 md:border-r md:border-b-0 lg:col-span-3">
                <div className="shrink-0 border-b border-slate-200 bg-slate-50 p-2.5">
                  <div className="relative">
                    <Search className="absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                    <input
                      value={seqSearch}
                      onChange={(e) => setSeqSearch(e.target.value)}
                      placeholder={`Filter ${sequences.length} buyers…`}
                      className="w-full rounded-lg border border-slate-200 bg-white py-1.5 pr-2 pl-8 text-xs focus:border-[#0F766E] focus:outline-none"
                    />
                  </div>
                </div>
                <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-2">
                  {filteredSequences.map((s) => {
                    const warnCount = s.messages?.reduce((acc, m) => acc + (m.lint_warnings?.length || 0), 0) || 0;
                    const active = selectedSeqId === s.id;
                    return (
                      <button
                        key={s.id}
                        type="button"
                        onClick={() => { setSelectedSeqId(s.id); setEditingMsgId(null); setSubjectPicker(null); }}
                        className={`mb-1 w-full rounded-xl px-3 py-2 text-left text-xs transition-colors ${
                          active ? "bg-[#1B365D] text-white" : "hover:bg-white"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1">
                          <p className="truncate font-bold">{s.company_name}</p>
                          <span className={`h-2 w-2 shrink-0 rounded-full ${warnCount > 0 ? "bg-amber-400" : "bg-emerald-500"}`} title={warnCount > 0 ? `${warnCount} warnings` : "Clean"} />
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
                </div>
              </div>

              {/* Right 5-Step AI Editor (smooth GPU-friendly independent scroll) */}
              <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain bg-slate-50/40 p-4 md:col-span-8 lg:col-span-9 sm:p-5">
                {selectedSeq ? (
                  <div className="space-y-3.5">
                    {/* Buyer Context Strip */}
                    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-3.5">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="text-sm font-bold text-slate-900">{selectedSeq.company_name}</h3>
                          <StatusPill status={selectedSeq.status} />
                        </div>
                        <p className="mt-0.5 text-[11px] text-slate-600">
                          {selectedSeq.recipient_email} · {selectedSeq.country}
                          {selectedSeq.industry_sector ? ` · ${selectedSeq.industry_sector}` : ""}
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <CopyButton value={selectedSeq.recipient_email} label="Copy Email" />
                        <button
                          type="button"
                          onClick={() => void handleEnrichSeq(selectedSeq)}
                          disabled={busy}
                          className="inline-flex items-center gap-1 rounded-md border border-teal-200 bg-teal-50 px-2.5 py-1 text-[11px] font-semibold text-[#0F766E] hover:bg-teal-100 disabled:opacity-60"
                        >
                          <ScanSearch className="h-3 w-3" /> Research Site
                        </button>
                        {selectedSeq.whatsapp ? (
                          <button
                            type="button"
                            onClick={() => void handleWaDraft(selectedSeq)}
                            className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-100"
                          >
                            <MessageCircle className="h-3 w-3" /> WA Opener
                          </button>
                        ) : null}
                        {selectedSeq.website_url ? (
                          <a href={selectedSeq.website_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-blue-700 hover:bg-slate-50">
                            <ExternalLink className="h-3 w-3" /> Site
                          </a>
                        ) : null}
                      </div>
                    </div>

                    {/* Touch Quick-Jump Pills (instant filter eliminates long scrolling) */}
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
                          style={{ contentVisibility: "auto", containIntrinsicSize: "240px" }}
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
                              {m.model_used ? <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[9.5px] text-slate-600">{m.model_used}</span> : null}
                              <StatusPill status={m.status} />
                              <CopyButton
                                value={`Subject: ${m.subject}\n\n${m.body_text}`}
                                label="Copy"
                                toastMessage={`Copied Touch ${m.touch_number} draft`}
                              />
                              {editable && !isEditing ? (
                                <button
                                  type="button"
                                  onClick={() => { setEditingMsgId(m.id); setEditSubject(m.subject); setEditBody(m.body_text); }}
                                  className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium hover:bg-slate-50"
                                >
                                  <Edit3 className="h-3 w-3" /> Edit
                                </button>
                              ) : null}
                            </div>
                          </div>

                          {/* Personalization Hits */}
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
                              <input value={editSubject} onChange={(e) => setEditSubject(e.target.value)} className="w-full rounded-lg border px-3 py-1.5 font-semibold" />
                              <textarea rows={8} value={editBody} onChange={(e) => setEditBody(e.target.value)} className="w-full rounded-lg border px-3 py-2 font-sans text-xs leading-relaxed" />
                              <div className="flex justify-end gap-2">
                                <button type="button" onClick={() => setEditingMsgId(null)} className="rounded-lg border px-3 py-1">Cancel</button>
                                <button type="button" onClick={() => void handleSaveDraft(m.id)} disabled={busy} className="inline-flex items-center gap-1 rounded-lg bg-[#0F766E] px-3 py-1 font-semibold text-white">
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
                                <button type="button" onClick={() => setSubjectPicker(null)} className="text-slate-400 hover:text-slate-700"><X className="h-3.5 w-3.5" /></button>
                              </div>
                              <div className="mt-2 flex flex-wrap gap-1.5">
                                {subjectPicker.subjects.map((subj) => (
                                  <button
                                    key={subj}
                                    type="button"
                                    onClick={() => void applySubjectVariant(m, subj)}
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
                              <button type="button" disabled={aiLoading} onClick={() => void handleAiRewrite(m, "regenerate")} className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-0.5 font-medium text-slate-600 hover:bg-slate-50">
                                <RefreshCw className="h-2.5 w-2.5" /> Regenerate
                              </button>
                              <button type="button" disabled={aiLoading} onClick={() => void handleAiRewrite(m, "shorter")} className="rounded-md border border-slate-200 px-2 py-0.5 font-medium text-slate-600 hover:bg-slate-50">
                                Shorter
                              </button>
                              <button type="button" disabled={aiLoading} onClick={() => void handleAiRewrite(m, "casual")} className="rounded-md border border-slate-200 px-2 py-0.5 font-medium text-slate-600 hover:bg-slate-50">
                                Casual
                              </button>
                              <button type="button" disabled={aiLoading} onClick={() => void handleAiRewrite(m, "subjects")} className="rounded-md border border-blue-200 bg-blue-50 px-2 py-0.5 font-semibold text-blue-700 hover:bg-blue-100">
                                Subject Ideas
                              </button>
                              <button type="button" disabled={aiLoading} onClick={() => void handleAiRewrite(m, "angle", { angle: "coa_specs" })} className="rounded-md border border-teal-200 bg-teal-50 px-2 py-0.5 font-medium text-[#0F766E] hover:bg-teal-100">
                                COA / Specs Angle
                              </button>
                              <button type="button" disabled={aiLoading} onClick={() => void handleAiRewrite(m, "angle", { angle: "sample_pack" })} className="rounded-md border border-teal-200 bg-teal-50 px-2 py-0.5 font-medium text-[#0F766E] hover:bg-teal-100">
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
        </div>
      ) : null}

      {/* WhatsApp Opener Modal */}
      {waModal ? (
        <div className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-900/50 p-4" onClick={() => setWaModal(null)}>
          <div className="w-full max-w-md rounded-2xl border bg-white p-5 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between border-b pb-3">
              <div>
                <h2 className="text-sm font-bold text-slate-900">WhatsApp Direct Opener</h2>
                <p className="text-[11px] text-slate-500">{waModal.company} · {waModal.whatsapp_number}</p>
              </div>
              <button type="button" onClick={() => setWaModal(null)} className="rounded p-1 hover:bg-slate-100"><X className="h-4 w-4" /></button>
            </div>
            <div className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50/70 p-3.5 text-xs leading-relaxed text-slate-800 whitespace-pre-wrap">
              {waModal.message}
            </div>
            <div className="mt-4 flex justify-end gap-2">
              <CopyButton value={waModal.message} label="Copy Message" />
              {waModal.wa_url ? (
                <a href={waModal.wa_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700">
                  Open WhatsApp
                </a>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title={`Delete "${deleteTarget?.name || ""}"?`}
        message="This permanently removes the campaign and all its generated drafts and sequences."
        confirmLabel="Delete Campaign"
        danger
        busy={busy}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (!deleteTarget) return;
          const t = deleteTarget;
          setDeleteTarget(null);
          void handleAction("Delete", async () => {
            await deleteCampaignApi(t.id, passcode);
            return `Deleted "${t.name}".`;
          });
        }}
      />
    </main>
  );
}
