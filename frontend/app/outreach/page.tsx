// frontend/app/outreach/page.tsx
"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  Edit3,
  Loader2,
  Mail,
  MailCheck,
  MessageSquareReply,
  Pause,
  Play,
  Plus,
  Send,
  Settings2,
  ShieldAlert,
  Trash2,
  Wand2,
  X,
} from "lucide-react";
import DraftStudioPanel, {
  type DraftStudioSendTarget,
} from "@/components/DraftStudioPanel";
import PasscodeInput from "@/components/PasscodeInput";
import { useProduct } from "@/components/ProductContext";
import TestEmailModal from "@/components/TestEmailModal";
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
  sendDraftMessageNowApi,
  triggerSchedulerTick,
  updateDraftMessageApi,
  updateSenderProfile,
} from "@/lib/v2-api";

export default function OutreachPage() {
  const { notify } = useToast();
  const { activeHsCode, hydrated, activeProduct, products } = useProduct();
  const [scopeAllHs, setScopeAllHs] = useState(false);
  const [campaigns, setCampaigns] = useState<OutreachCampaign[]>([]);
  const [passcode, setPasscode] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [useLlm, setUseLlm] = useState(false);
  const [batchLimit, setBatchLimit] = useState<number>(100);
  const [includeFlagged, setIncludeFlagged] = useState(false);

  // Create campaign modal
  const [newOpen, setNewOpen] = useState(false);
  const [name, setName] = useState(`HS ${activeHsCode || "281511"} — Africa Outreach Batch`);
  const [hsCode, setHsCode] = useState(activeHsCode || "281511");
  const [autoEnrollOnCreate, setAutoEnrollOnCreate] = useState(true);

  useEffect(() => {
    const t = window.setTimeout(() => {
      if (activeHsCode) {
        setHsCode(activeHsCode);
        setName(`HS ${activeHsCode} — ${activeProduct?.label || "Export"} Outreach Batch`);
      }
    }, 0);
    return () => window.clearTimeout(t);
  }, [activeHsCode, activeProduct?.label]);
  const [tone, setTone] = useState("direct_peer");
  const [language, setLanguage] = useState("en");
  const [minGap, setMinGap] = useState(2);
  const [maxGap, setMaxGap] = useState(3);
  const [dailyCap, setDailyCap] = useState(40);
  const [dryRun, setDryRun] = useState(true);

  // Delete confirmation
  const [deleteTarget, setDeleteTarget] = useState<OutreachCampaign | null>(null);
  const [testEmailOpen, setTestEmailOpen] = useState(false);

  // Sender profile modal
  const [senderOpen, setSenderOpen] = useState(false);
  const [sender, setSender] = useState<SenderProfileData | null>(null);

  // Shared Draft Studio state (powers BOTH inline panel AND fullscreen modal!)
  const [activeCampaignId, setActiveCampaignId] = useState<number | null>(null);
  const [reviewOpen, setReviewOpen] = useState(false);
  const [sequences, setSequences] = useState<OutreachSequence[]>([]);
  const [seqPage, setSeqPage] = useState(1);
  const [seqPages, setSeqPages] = useState(1);
  const [seqTotal, setSeqTotal] = useState(0);
  const [seqSearch, setSeqSearch] = useState("");
  const [seqLoading, setSeqLoading] = useState(false);
  const [selectedSeqId, setSelectedSeqId] = useState<number | null>(null);
  const [aiBusyId, setAiBusyId] = useState<number | null>(null);
  const [subjectPicker, setSubjectPicker] = useState<{ msgId: number; subjects: string[] } | null>(null);
  const [waModal, setWaModal] = useState<{ company: string; whatsapp_number: string; message: string; wa_url: string } | null>(null);
  const [sendTarget, setSendTarget] = useState<DraftStudioSendTarget | null>(null);

  useBodyScrollLock(Boolean(reviewOpen || newOpen || senderOpen || waModal || testEmailOpen));

  useEffect(() => {
    const t = window.setTimeout(() => setPasscode(getStoredPasscode()), 0);
    return () => window.clearTimeout(t);
  }, []);

  const load = useCallback(async () => {
    if (!hydrated) return;
    setLoading(true);
    try {
      const res = await fetchCampaigns(scopeAllHs ? "" : activeHsCode);
      setCampaigns(res.items);
      // Reset stale Draft Studio state if active campaign is outside this HS scope
      if (activeCampaignId && !res.items.some((c) => c.id === activeCampaignId)) {
        setActiveCampaignId(null);
        setSequences([]);
        setSelectedSeqId(null);
        setSeqTotal(0);
        setSeqPage(1);
        setSeqPages(1);
      }
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not load campaigns.", "error");
    } finally {
      setLoading(false);
    }
  }, [hydrated, scopeAllHs, activeHsCode, activeCampaignId, notify]);

  useEffect(() => {
    const t = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(t);
  }, [load]);

  const loadSequencesFor = useCallback(
    async (campaignId: number, pageNum = 1, searchStr = "") => {
      setSeqLoading(true);
      try {
        const res = await fetchCampaignSequences(campaignId, {
          page: pageNum,
          limit: 25,
          search: searchStr,
        });
        setSequences(res.items);
        setSeqPage(res.page || 1);
        setSeqPages(res.pages || 1);
        setSeqTotal(res.total ?? res.items.length);
        setSelectedSeqId((prev) =>
          prev && res.items.some((s) => s.id === prev) ? prev : (res.items[0]?.id ?? null)
        );
      } catch (err) {
        notify(err instanceof Error ? err.message : "Could not load campaign drafts.", "error");
      } finally {
        setSeqLoading(false);
      }
    },
    [notify]
  );

  // Auto-load the first campaign that has enrolled buyers into the inline Draft Studio
  useEffect(() => {
    if (!campaigns.length) {
      const t = window.setTimeout(() => {
        setSequences([]);
        setSelectedSeqId(null);
        setSeqTotal(0);
      }, 0);
      return () => window.clearTimeout(t);
    }
    const validActive =
      activeCampaignId && campaigns.some((c) => c.id === activeCampaignId && c.analytics.total_sequences > 0)
        ? activeCampaignId
        : (campaigns.find((c) => c.analytics.total_sequences > 0)?.id ?? null);
    if (!validActive) return;
    if (validActive !== activeCampaignId) {
      const t = window.setTimeout(() => {
        setActiveCampaignId(validActive);
        setSeqPage(1);
        setSeqSearch("");
      }, 0);
      return () => window.clearTimeout(t);
    }
    const t = window.setTimeout(() => void loadSequencesFor(validActive, seqPage, seqSearch), 220);
    return () => window.clearTimeout(t);
  }, [campaigns, activeCampaignId, seqPage, seqSearch, loadSequencesFor]);

  const openSenderModal = async () => {
    try {
      const data = await fetchSenderProfile();
      setSender(data);
      setSenderOpen(true);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not load sender profile.", "error");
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
      if (autoEnrollOnCreate) {
        const enrolled = await enrollCampaign(res.id, passcode, useLlm, undefined, {
          autoSelectLimit: batchLimit,
          includeFlagged,
        });
        notify(
          `Created "${res.name}" & drafted ${enrolled.enrolled} buyer(s) (${enrolled.skipped.length} skipped).`,
          "success"
        );
        setActiveCampaignId(res.id);
      } else {
        notify(`Created "${res.name}" — click "Enroll & Draft" when ready.`, "success");
      }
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
    setActiveCampaignId(camp.id);
    setSubjectPicker(null);
    await loadSequencesFor(camp.id);
    setReviewOpen(true);
  };

  const handleSaveDraft = async (messageId: number, subject: string, body: string) => {
    setBusy(true);
    try {
      const res = await updateDraftMessageApi(messageId, subject, body, passcode);
      setSequences((prev) =>
        prev.map((seq) => ({
          ...seq,
          messages: seq.messages?.map((m) =>
            m.id === messageId
              ? { ...m, subject: res.subject, body_text: body, lint_warnings: res.lint_warnings, quality: res.quality }
              : m
          ),
        }))
      );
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
        notify(`Rewritten via ${res.model_used} (${res.quality?.score ?? 90}/100)`, "success");
      }
    } catch (err) {
      notify(err instanceof Error ? err.message : "AI rewrite failed — check passcode.", "error");
    } finally {
      setAiBusyId(null);
    }
  };

  const applySubjectVariant = async (m: OutreachMessage, newSubj: string) => {
    await handleSaveDraft(m.id, newSubj, m.body_text);
    setSubjectPicker(null);
  };

  const handleWaDraft = async (seq: OutreachSequence) => {
    try {
      const res = await fetchWhatsappDraftApi(seq.buyer_id);
      setWaModal({ company: seq.company_name, ...res });
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not generate WhatsApp opener.", "error");
    }
  };

  const handleEnrichSeq = async (seq: OutreachSequence) => {
    setBusy(true);
    try {
      await enrichBuyerApi(seq.buyer_id, passcode, true);
      notify(`Researched ${seq.company_name} live — future rewrites will cite their site!`, "success");
      setSequences((prev) =>
        prev.map((s) => (s.id === seq.id ? { ...s, has_enrichment: true } : s))
      );
    } catch (err) {
      notify(err instanceof Error ? err.message : "Site research failed — check passcode.", "error");
    } finally {
      setBusy(false);
    }
  };

  const totals = useMemo(() => {
    return campaigns.reduce(
      (acc, c) => ({
        active: acc.active + (c.status === "active" ? 1 : 0),
        drafts: acc.drafts + (c.analytics.by_status?.draft || 0),
        enrolled: acc.enrolled + c.analytics.total_sequences,
        sent: acc.sent + c.analytics.emails_sent,
        replied: acc.replied + c.analytics.replied_sequences,
        issues: acc.issues + (c.analytics.by_status?.bounced || 0) + (c.analytics.by_status?.unsubscribed || 0),
      }),
      { active: 0, drafts: 0, enrolled: 0, sent: 0, replied: 0, issues: 0 }
    );
  }, [campaigns]);
  const replyRate = totals.enrolled ? Math.round((totals.replied / totals.enrolled) * 100) : 0;

  const campaignsWithDrafts = useMemo(
    () => campaigns.filter((c) => c.analytics.total_sequences > 0),
    [campaigns]
  );
  const activeCampaign = useMemo(
    () => campaigns.find((c) => c.id === activeCampaignId) || null,
    [campaigns, activeCampaignId]
  );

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
              onClick={() => setTestEmailOpen(true)}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-teal-200 bg-teal-50 px-3 py-2 text-xs font-semibold text-[#0F766E] hover:bg-teal-100"
              title="Send a test email to yourself to verify Brevo"
            >
              <MailCheck className="h-3.5 w-3.5" /> Test Email
            </button>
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
        <KpiRibbon count={5}>
          <KpiCard label="Active Campaigns" value={totals.active} sub={`${campaigns.length} total`} icon={Play} tone="navy" />
          <KpiCard label="Pending Drafts" value={totals.drafts} sub="Ready to review" icon={Edit3} tone="amber" />
          <KpiCard label="Emails Sent" value={totals.sent} sub={`${totals.enrolled} enrolled`} icon={Send} tone="blue" />
          <KpiCard label="Replies" value={totals.replied} sub={`${replyRate}% reply rate`} icon={MessageSquareReply} tone="emerald" />
          <KpiCard label="Bounced / Unsub" value={totals.issues} sub="Auto-suppressed" icon={ShieldAlert} tone="rose" />
        </KpiRibbon>
      )}

      {/* HS Scope, AI Draft Mode & Enroll Batch Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-[11px] font-semibold">
            <button
              type="button"
              onClick={() => setScopeAllHs(false)}
              className={`rounded-md px-2.5 py-1 transition ${!scopeAllHs ? "bg-[#1B365D] text-white" : "text-slate-600 hover:text-slate-900"}`}
            >
              HS {activeHsCode}
            </button>
            <button
              type="button"
              onClick={() => setScopeAllHs(true)}
              className={`rounded-md px-2.5 py-1 transition ${scopeAllHs ? "bg-[#1B365D] text-white" : "text-slate-600 hover:text-slate-900"}`}
            >
              All HS
            </button>
          </div>
          <label className="inline-flex cursor-pointer items-center gap-1.5 text-slate-700" title="Leave unchecked for instant zero-LLM industry-tailored templates; click AI Rewrite on any draft you want to polish">
            <input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} className="accent-[#0F766E]" />
            <Wand2 className="h-3.5 w-3.5 text-[#0F766E]" />
            <span>AI on enroll</span>
          </label>
          <label className="inline-flex cursor-pointer items-center gap-1.5 text-slate-700" title="Include buyers flagged with foreign phone numbers (MX-invalid and noise domains are still skipped)">
            <input type="checkbox" checked={includeFlagged} onChange={(e) => setIncludeFlagged(e.target.checked)} className="accent-amber-600" />
            <span>Include foreign-phone flagged</span>
          </label>
          <label className="inline-flex items-center gap-1.5 text-slate-600">
            <span>Batch:</span>
            <select
              value={batchLimit}
              onChange={(e) => setBatchLimit(Number(e.target.value))}
              className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] font-semibold text-slate-800"
            >
              <option value={25}>25</option>
              <option value={50}>50</option>
              <option value={100}>100</option>
              <option value={500}>All (up to 500)</option>
            </select>
          </label>
        </div>
        <div className="flex items-center gap-2">
          <RefreshingPill show={loading && campaigns.length > 0} />
          <button
            type="button"
            onClick={() => void openSenderModal()}
            className="text-[11px] font-semibold text-[#0F766E] hover:underline"
          >
            Edit Sender Credibility &amp; MOQ →
          </button>
        </div>
      </div>

      {/* Campaigns List */}
      {loading && campaigns.length === 0 ? (
        <ListRowsSkeleton rows={3} />
      ) : campaigns.length === 0 ? (
        <EmptyState
          icon={Mail}
          title="No outreach campaigns yet"
          description="Create your first campaign to enroll verified local buyers and generate natural 5-step email sequences."
          action={
            <button type="button" onClick={() => setNewOpen(true)} className="rounded-lg bg-[#1B365D] px-4 py-2 text-xs font-semibold text-white">
              Create Campaign
            </button>
          }
        />
      ) : (
        <div className="space-y-3">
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
                          const res = await enrollCampaign(c.id, passcode, useLlm, undefined, {
                            autoSelectLimit: batchLimit,
                            includeFlagged,
                          });
                          if (c.id === activeCampaignId || !activeCampaignId) {
                            await loadSequencesFor(c.id, 1, seqSearch);
                          }
                          const brk = res.skipped_breakdown
                            ? Object.entries(res.skipped_breakdown)
                                .map(([k, v]) => `${v} ${k.replace(/_/g, " ")}`)
                                .join(", ")
                            : "";
                          return `Drafted ${res.enrolled} fresh buyer(s)${brk ? ` · skipped: ${brk}` : ""}.`;
                        })
                      }
                      disabled={busy}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
                    >
                      <Play className="h-3.5 w-3.5" />
                      {c.analytics.total_sequences > 0 ? "Draft Next Batch" : "Enroll & Draft"}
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

                {c.eligibility ? (
                  <p className="mt-2 rounded-lg border border-slate-100 bg-slate-50/80 px-2.5 py-1.5 text-[11px] text-slate-600">
                    <span className="font-semibold text-slate-800">{c.eligibility.with_email}</span> buyer(s) with email in HS {c.hs_code} ({c.eligibility.total_buyers_hs} total) ·{" "}
                    <span className="font-semibold text-[#0F766E]">{c.eligibility.eligible_unenrolled}</span> clean un-enrolled ready
                    {c.eligibility.skipped_total > 0 ? (
                      <span className="text-slate-500">
                        {" "}· {c.eligibility.skipped_total} filtered ({Object.entries(c.eligibility.skipped_counts).map(([k, v]) => `${v} ${k.replace(/_/g, " ")}`).join(", ")})
                      </span>
                    ) : null}
                  </p>
                ) : null}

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

      {/* Full Inline Draft Studio (exact same component & features as fullscreen modal!) */}
      {campaignsWithDrafts.length > 0 ? (
        seqLoading && sequences.length === 0 ? (
          <ListRowsSkeleton rows={5} />
        ) : (
          <DraftStudioPanel
            mode="inline"
            campaign={activeCampaign}
            campaigns={campaignsWithDrafts}
            onSelectCampaign={(id) => {
              setActiveCampaignId(id);
              setSeqPage(1);
              setSeqSearch("");
              setSubjectPicker(null);
            }}
            sequences={sequences}
            selectedSeqId={selectedSeqId}
            onSelectSeqId={setSelectedSeqId}
            seqPage={seqPage}
            seqPages={seqPages}
            seqTotal={seqTotal}
            onSeqPageChange={(p) => setSeqPage(p)}
            onSeqSearchChange={(q) => {
              setSeqSearch(q);
              setSeqPage(1);
            }}
            passcode={passcode}
            busy={busy}
            aiBusyId={aiBusyId}
            subjectPicker={subjectPicker}
            onDismissSubjectPicker={() => setSubjectPicker(null)}
            onSaveDraft={handleSaveDraft}
            onAiRewrite={handleAiRewrite}
            onApplySubjectVariant={applySubjectVariant}
            onEnrichSeq={handleEnrichSeq}
            onWaDraft={handleWaDraft}
            onRequestSend={setSendTarget}
            onExpand={() => setReviewOpen(true)}
          />
        )
      ) : null}

      {/* Fullscreen Draft Studio Modal (shares exact same component!) */}
      {reviewOpen ? (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/55" onClick={() => setReviewOpen(false)}>
          <div onClick={(e) => e.stopPropagation()} className="flex h-dvh w-full max-w-6xl">
            <DraftStudioPanel
              mode="modal"
              campaign={activeCampaign}
              sequences={sequences}
              selectedSeqId={selectedSeqId}
              onSelectSeqId={setSelectedSeqId}
              seqPage={seqPage}
              seqPages={seqPages}
              seqTotal={seqTotal}
              onSeqPageChange={(p) => setSeqPage(p)}
              onSeqSearchChange={(q) => {
                setSeqSearch(q);
                setSeqPage(1);
              }}
              passcode={passcode}
              busy={busy}
              aiBusyId={aiBusyId}
              subjectPicker={subjectPicker}
              onDismissSubjectPicker={() => setSubjectPicker(null)}
              onSaveDraft={handleSaveDraft}
              onAiRewrite={handleAiRewrite}
              onApplySubjectVariant={applySubjectVariant}
              onEnrichSeq={handleEnrichSeq}
              onWaDraft={handleWaDraft}
              onRequestSend={setSendTarget}
              onClose={() => setReviewOpen(false)}
            />
          </div>
        </div>
      ) : null}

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
                    {products.length > 0 ? (
                      products.map((p) => (
                        <option key={p.hs_code} value={p.hs_code}>
                          HS {p.hs_code} · {p.label}
                        </option>
                      ))
                    ) : (
                      <>
                        <option value="281511">HS 281511 · Caustic Soda</option>
                        <option value="2840">HS 2840 · Borax</option>
                        <option value="130120">HS 130120 · Gum Arabic</option>
                      </>
                    )}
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
              <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-teal-200 bg-teal-50/70 px-3 py-2 font-medium text-[#0F766E]">
                <input
                  type="checkbox"
                  checked={autoEnrollOnCreate}
                  onChange={(e) => setAutoEnrollOnCreate(e.target.checked)}
                />
                Enroll &amp; draft up to {batchLimit} clean buyers immediately after creating campaign
              </label>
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
              <label className="block"><span className="font-semibold">Sender Email</span><input value={sender.sender_email} onChange={(e) => setSender({ ...sender, sender_email: e.target.value })} placeholder="Uses BREVO_SENDER_EMAIL from .env" className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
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

      <TestEmailModal open={testEmailOpen} onClose={() => setTestEmailOpen(false)} />
      <ConfirmDialog
        open={Boolean(sendTarget)}
        title={sendTarget?.dryRun ? `Simulate Touch ${sendTarget.touchNumber}?` : `Send Touch ${sendTarget?.touchNumber} Live via Brevo?`}
        message={
          sendTarget
            ? sendTarget.dryRun
              ? `Dry-run mode is on for this campaign — this will simulate sending "${sendTarget.subject}" to ${sendTarget.toEmail}.`
              : `This will immediately send "${sendTarget.subject}" to ${sendTarget.toEmail} (${sendTarget.companyName}) via Brevo.`
            : ""
        }
        confirmLabel={sendTarget?.dryRun ? "Simulate Send" : "Send Now"}
        busy={busy}
        onCancel={() => setSendTarget(null)}
        onConfirm={() => {
          if (!sendTarget) return;
          const t = sendTarget;
          setSendTarget(null);
          void (async () => {
            setBusy(true);
            try {
              const res = await sendDraftMessageNowApi(t.msgId, t.dryRun, passcode);
              notify(
                res.dry_run
                  ? `Dry-run simulated Touch ${res.touch_number} to ${res.to_email}`
                  : `Sent Touch ${res.touch_number} live via Brevo to ${res.to_email}`,
                "success"
              );
              if (activeCampaignId) {
                await loadSequencesFor(activeCampaignId);
              }
              await load();
            } catch (err) {
              notify(err instanceof Error ? err.message : "Failed to send message.", "error");
            } finally {
              setBusy(false);
            }
          })();
        }}
      />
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
