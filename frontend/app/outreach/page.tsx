// frontend/app/outreach/page.tsx
"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Edit3,
  Loader2,
  Mail,
  Pause,
  Play,
  Plus,
  Save,
  Send,
  Settings2,
  Trash2,
  X,
} from "lucide-react";
import PasscodeInput from "@/components/PasscodeInput";
import { getStoredPasscode } from "@/lib/api";
import {
  type OutreachCampaign,
  type OutreachSequence,
  type SenderProfileData,
  approveCampaign,
  createCampaign,
  deleteCampaignApi,
  enrollCampaign,
  fetchCampaignSequences,
  fetchCampaigns,
  fetchSenderProfile,
  pauseCampaignApi,
  resumeCampaignApi,
  triggerSchedulerTick,
  updateDraftMessageApi,
  updateSenderProfile,
} from "@/lib/v2-api";

export default function OutreachPage() {
  const [campaigns, setCampaigns] = useState<OutreachCampaign[]>([]);
  const [passcode, setPasscode] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  // New Campaign Modal state
  const [newOpen, setNewOpen] = useState(false);
  const [name, setName] = useState("HS 281511 Africa Q1 Outreach");
  const [hsCode, setHsCode] = useState("281511");
  const [tone, setTone] = useState("formal_procurement");
  const [language, setLanguage] = useState("en");
  const [minGap, setMinGap] = useState(2);
  const [maxGap, setMaxGap] = useState(3);
  const [dailyCap, setDailyCap] = useState(25);
  const [dryRun, setDryRun] = useState(true);
  const [useLlm, setUseLlm] = useState(true);

  // Sender Profile Modal state
  const [senderOpen, setSenderOpen] = useState(false);
  const [sender, setSender] = useState<SenderProfileData | null>(null);

  // Draft Review Drawer state
  const [reviewOpen, setReviewOpen] = useState(false);
  const [reviewTitle, setReviewTitle] = useState("");
  const [reviewCampaignId, setReviewCampaignId] = useState<number | null>(null);
  const [sequences, setSequences] = useState<OutreachSequence[]>([]);
  const [selectedSeqId, setSelectedSeqId] = useState<number | null>(null);
  const [editingMsgId, setEditingMsgId] = useState<number | null>(null);
  const [editSubject, setEditSubject] = useState("");
  const [editBody, setEditBody] = useState("");

  useEffect(() => {
    setPasscode(getStoredPasscode());
  }, []);

  const load = useCallback(async () => {
    try {
      const res = await fetchCampaigns();
      setCampaigns(res.items);
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Could not load campaigns." });
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const openSenderModal = async () => {
    try {
      const prof = await fetchSenderProfile();
      setSender(prof);
      setSenderOpen(true);
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Failed to load sender profile." });
    }
  };

  const saveSender = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!sender) return;
    setBusy(true);
    try {
      await updateSenderProfile(sender, passcode);
      setMsg({ type: "ok", text: "Sender profile updated (used for personalized signatures & compliance footer)." });
      setSenderOpen(false);
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Failed to save sender profile." });
    } finally {
      setBusy(false);
    }
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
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
      setMsg({
        type: "ok",
        text: `Created "${res.name}" (#${res.id}). Next: click "Enroll & Draft 5-Step" to select top clean leads and generate personalized drafts.`,
      });
      await load();
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Create failed." });
    } finally {
      setBusy(false);
    }
  };

  const handleAction = async (label: string, fn: () => Promise<string>) => {
    setBusy(true);
    setMsg(null);
    try {
      const text = await fn();
      setMsg({ type: "ok", text });
      await load();
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : `${label} failed.` });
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
      setEditingMsgId(null);
      setReviewOpen(true);
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Could not load campaign drafts." });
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
            m.id === messageId ? { ...m, subject: res.subject, body_text: editBody, lint_warnings: res.lint_warnings } : m
          ),
        }))
      );
      setEditingMsgId(null);
      setMsg({
        type: "ok",
        text: res.lint_warnings.length
          ? `Draft saved with ${res.lint_warnings.length} warning(s).`
          : "Draft saved cleanly.",
      });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Could not save draft." });
    } finally {
      setBusy(false);
    }
  };

  const selectedSeq = sequences.find((s) => s.id === selectedSeqId) || null;

  return (
    <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="flex items-center gap-2 text-xl font-bold text-slate-900">
            <Mail className="h-5 w-5 text-[#1B365D]" />
            Outreach Campaigns &amp; 5-Step Sequencer
          </h1>
          <p className="text-xs text-slate-500">
            Create campaign → generate tailored 5-touch drafts → review/edit inline → approve → auto-stop on reply or 5/5 emails.
          </p>
        </div>
        <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:items-center">
          <PasscodeInput value={passcode} onChange={setPasscode} placeholder="Passcode" />
          <div className="grid grid-cols-3 gap-2 sm:flex">
            <button
              onClick={() => void openSenderModal()}
              className="inline-flex items-center justify-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <Settings2 className="h-3.5 w-3.5" />
              Sender
            </button>
            <button
              onClick={() => setNewOpen(true)}
              className="inline-flex items-center justify-center gap-1 rounded-lg bg-[#1B365D] px-3 py-2 text-xs font-semibold text-white hover:bg-[#132846]"
            >
              <Plus className="h-3.5 w-3.5" />
              New
            </button>
            <button
              onClick={() =>
                void handleAction("Scheduler tick", async () => {
                  const res = await triggerSchedulerTick(passcode);
                  return `Scheduler tick complete: ${res.sent} sent · ${res.stopped} auto-stopped · ${res.deferred} deferred · ${res.failed} failed.`;
                })
              }
              disabled={busy}
              className="inline-flex items-center justify-center gap-1 rounded-lg bg-[#0F766E] px-3 py-2 text-xs font-semibold text-white hover:bg-[#0b5c56] disabled:opacity-60"
            >
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
              Run Tick
            </button>
          </div>
        </div>
      </div>

      {msg ? (
        <div
          className={`flex items-start justify-between gap-2 rounded-xl border px-4 py-3 text-xs ${
            msg.type === "err"
              ? "border-rose-200 bg-rose-50 text-rose-700"
              : "border-emerald-200 bg-emerald-50 text-emerald-800"
          }`}
        >
          <span>{msg.text}</span>
          <button onClick={() => setMsg(null)} className="opacity-70 hover:opacity-100"><X className="h-3.5 w-3.5" /></button>
        </div>
      ) : null}

      <label className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-700">
        <input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} className="accent-[#0F766E]" />
        Use AI (Gemini / Groq) when enrolling new buyers (auto-falls back to grounded templates if rate-limited)
      </label>

      <div className="space-y-4">
        {campaigns.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
            <Mail className="mx-auto h-8 w-8 text-slate-300" />
            <p className="mt-2 text-sm font-semibold text-slate-700">No outreach campaigns yet</p>
            <p className="mt-1 text-xs text-slate-500">Click &ldquo;New&rdquo; to set up your first 5-step sequence with safe DRY RUN mode.</p>
          </div>
        ) : (
          campaigns.map((c) => (
            <div key={c.id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs sm:p-5">
              <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-sm font-bold text-slate-900">{c.name}</h2>
                    <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10.5px] font-semibold uppercase text-slate-700">{c.status}</span>
                    {c.dry_run ? (
                      <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[10.5px] font-semibold text-amber-700">DRY RUN</span>
                    ) : (
                      <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10.5px] font-semibold text-emerald-700">BREVO LIVE</span>
                    )}
                  </div>
                  <p className="mt-1 text-[11px] text-slate-500">
                    HS {c.hs_code} · Max {c.max_touches} touches · Gap {c.min_business_days}–{c.max_business_days} business days · Cap {c.daily_send_cap}/day
                  </p>
                </div>

                <div className="flex flex-wrap gap-2">
                  <button
                    onClick={() => void openDraftReview(c)}
                    disabled={busy || c.analytics.total_sequences === 0}
                    className="inline-flex items-center gap-1 rounded-lg border border-[#0F766E]/30 bg-teal-50 px-3 py-1.5 text-xs font-semibold text-[#0F766E] hover:bg-teal-100 disabled:opacity-45"
                  >
                    <Edit3 className="h-3.5 w-3.5" />
                    View / Edit Drafts ({c.analytics.total_sequences * c.max_touches})
                  </button>
                  <button
                    onClick={() =>
                      void handleAction("Enroll", async () => {
                        const res = await enrollCampaign(c.id, passcode, useLlm);
                        return `Enrolled ${res.enrolled} buyer(s) & created ${res.enrolled * c.max_touches} draft(s) (${res.skipped.length} skipped as duplicate/foreign/invalid). Click "View / Edit Drafts" to inspect!`;
                      })
                    }
                    disabled={busy}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
                  >
                    <Play className="h-3.5 w-3.5" />
                    Enroll &amp; Draft
                  </button>
                  <button
                    onClick={() =>
                      void handleAction("Approve", async () => {
                        const res = await approveCampaign(c.id, passcode);
                        return `Approved & scheduled ${res.approved_count} buyer sequence(s). Click "Run Tick" to dispatch due Touch 1 emails.`;
                      })
                    }
                    disabled={busy}
                    className="inline-flex items-center gap-1 rounded-lg bg-[#1B365D] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#132846] disabled:opacity-60"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Approve All
                  </button>
                  {c.status === "paused" ? (
                    <button
                      onClick={() => void handleAction("Resume", async () => { await resumeCampaignApi(c.id, passcode); return `Resumed "${c.name}".`; })}
                      className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs text-emerald-700 hover:bg-emerald-50"
                      title="Resume campaign"
                    >
                      <Play className="h-3.5 w-3.5" />
                    </button>
                  ) : (
                    <button
                      onClick={() => void handleAction("Pause", async () => { await pauseCampaignApi(c.id, passcode); return `Paused "${c.name}".`; })}
                      className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs text-amber-700 hover:bg-amber-50"
                      title="Pause campaign"
                    >
                      <Pause className="h-3.5 w-3.5" />
                    </button>
                  )}
                  <button
                    onClick={() => {
                      if (!window.confirm(`Delete campaign "${c.name}" and all its drafts?`)) return;
                      void handleAction("Delete", async () => { await deleteCampaignApi(c.id, passcode); return `Deleted "${c.name}".`; });
                    }}
                    className="inline-flex items-center gap-1 rounded-lg border border-rose-200 px-2.5 py-1.5 text-xs text-rose-600 hover:bg-rose-50"
                    title="Delete campaign"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              <div className="mt-4 grid grid-cols-3 gap-2 text-center sm:grid-cols-6">
                {[
                  ["Enrolled", c.analytics.total_sequences],
                  ["Sent", c.analytics.emails_sent],
                  ["Replied", c.analytics.replied_sequences],
                  ["Done 5/5", c.analytics.completed_no_reply],
                  ["Unsub", c.analytics.unsubscribed_sequences],
                  ["Reply %", `${c.analytics.reply_rate_pct}%`],
                ].map(([lbl, val]) => (
                  <div key={String(lbl)} className="rounded-lg bg-slate-50 p-2.5">
                    <p className="text-[10.5px] text-slate-500">{lbl}</p>
                    <p className="text-base font-bold text-slate-900 tabular-nums">{val}</p>
                  </div>
                ))}
              </div>
            </div>
          ))
        )}
      </div>

      {/* Guided New Campaign Modal */}
      {newOpen ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4" onClick={() => setNewOpen(false)}>
          <form onSubmit={handleCreate} className="w-full max-w-lg space-y-4 rounded-2xl border bg-white p-5 shadow-2xl sm:p-6" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between border-b pb-3">
              <div>
                <h2 className="text-base font-bold text-slate-900">Create Outreach Campaign</h2>
                <p className="text-xs text-slate-500">Sets up a 5-step sequence with automatic reply, bounce &amp; opt-out stop rules.</p>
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
                  <label className="mb-1 block font-semibold text-slate-700">Tone</label>
                  <select value={tone} onChange={(e) => setTone(e.target.value)} className="w-full rounded-lg border px-2.5 py-2">
                    <option value="formal_procurement">Formal Procurement</option>
                    <option value="concise_executive">Concise Executive</option>
                    <option value="friendly_export">Friendly Export</option>
                  </select>
                </div>
              </div>
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="mb-1 block font-semibold text-slate-700">Min Gap (biz d)</label>
                  <input type="number" min={1} max={10} value={minGap} onChange={(e) => setMinGap(Number(e.target.value))} className="w-full rounded-lg border px-2.5 py-2" />
                </div>
                <div>
                  <label className="mb-1 block font-semibold text-slate-700">Max Gap (biz d)</label>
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
              <div className="rounded-lg bg-slate-50 p-3 text-[11px] text-slate-600">
                <strong>What happens next:</strong> Campaign starts in <code>draft</code>. You enroll clean verified buyers (foreign-phone/noise leads auto-skipped), inspect/edit all 5 drafts per buyer, then click <strong>Approve All</strong> when ready.
              </div>
            </div>
            <div className="flex justify-end gap-2 border-t pt-3">
              <button type="button" onClick={() => setNewOpen(false)} className="rounded-lg border px-4 py-2 text-xs font-medium">Cancel</button>
              <button type="submit" disabled={busy} className="rounded-lg bg-[#1B365D] px-4 py-2 text-xs font-semibold text-white">Create Campaign</button>
            </div>
          </form>
        </div>
      ) : null}

      {/* Sender Profile Modal */}
      {senderOpen && sender ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4" onClick={() => setSenderOpen(false)}>
          <form onSubmit={saveSender} className="max-h-[90dvh] w-full max-w-lg space-y-3 overflow-y-auto rounded-2xl border bg-white p-5 shadow-2xl sm:p-6" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between border-b pb-3">
              <div>
                <h2 className="text-base font-bold text-slate-900">Sender &amp; Compliance Profile</h2>
                <p className="text-xs text-slate-500">Injected into AI drafts &amp; required CAN-SPAM physical address footer.</p>
              </div>
              <button type="button" onClick={() => setSenderOpen(false)} className="rounded p-1 hover:bg-slate-100"><X className="h-4 w-4" /></button>
            </div>
            <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-2">
              <label className="block"><span className="font-semibold">Company Name</span><input value={sender.company_name} onChange={(e) => setSender({ ...sender, company_name: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
              <label className="block"><span className="font-semibold">Sender Name</span><input value={sender.sender_name} onChange={(e) => setSender({ ...sender, sender_name: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
              <label className="block"><span className="font-semibold">Sender Email</span><input value={sender.sender_email} onChange={(e) => setSender({ ...sender, sender_email: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
              <label className="block"><span className="font-semibold">Ports of Loading</span><input value={sender.ports_of_loading} onChange={(e) => setSender({ ...sender, ports_of_loading: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
            </div>
            <label className="block text-xs"><span className="font-semibold">Physical Postal Address</span><input value={sender.physical_address} onChange={(e) => setSender({ ...sender, physical_address: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
            <label className="block text-xs"><span className="font-semibold">Signature</span><textarea rows={3} value={sender.signature} onChange={(e) => setSender({ ...sender, signature: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-1.5" /></label>
            <div className="flex justify-end gap-2 border-t pt-3">
              <button type="button" onClick={() => setSenderOpen(false)} className="rounded-lg border px-4 py-2 text-xs">Cancel</button>
              <button type="submit" disabled={busy} className="rounded-lg bg-[#0F766E] px-4 py-2 text-xs font-semibold text-white">Save Profile</button>
            </div>
          </form>
        </div>
      ) : null}

      {/* Full Draft Review & Inline Editor Drawer */}
      {reviewOpen ? (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/50" onClick={() => setReviewOpen(false)}>
          <div className="flex h-full w-full max-w-5xl flex-col bg-white shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between border-b px-5 py-3.5">
              <div>
                <h2 className="text-base font-bold text-slate-900">Draft Review · {reviewTitle}</h2>
                <p className="text-xs text-slate-500">
                  {sequences.length} enrolled buyer(s) · Campaign #{reviewCampaignId} · Click any lead to view or edit all 5 touches inline.
                </p>
              </div>
              <button onClick={() => setReviewOpen(false)} className="rounded-lg p-1.5 hover:bg-slate-100"><X className="h-4.5 w-4.5" /></button>
            </div>

            <div className="grid min-h-0 flex-1 grid-cols-1 md:grid-cols-3">
              {/* Left Buyer List */}
              <div className="max-h-56 overflow-y-auto border-b border-slate-200 bg-slate-50 p-2 md:max-h-none md:border-r md:border-b-0">
                {sequences.map((s) => (
                  <button
                    key={s.id}
                    onClick={() => {
                      setSelectedSeqId(s.id);
                      setEditingMsgId(null);
                    }}
                    className={`mb-1 w-full rounded-lg px-3 py-2 text-left text-xs transition ${
                      selectedSeqId === s.id ? "bg-[#1B365D] text-white" : "hover:bg-white"
                    }`}
                  >
                    <p className="truncate font-semibold">{s.company_name}</p>
                    <p className={`truncate text-[10.5px] ${selectedSeqId === s.id ? "text-slate-200" : "text-slate-500"}`}>
                      {s.country} · {s.recipient_email}
                    </p>
                    <span className={`mt-1 inline-block rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${selectedSeqId === s.id ? "bg-white/20 text-white" : "bg-slate-200 text-slate-700"}`}>
                      {s.status} · {s.current_touch}/{s.max_touches}
                    </span>
                  </button>
                ))}
              </div>

              {/* Right 5-Step Draft Editor */}
              <div className="overflow-y-auto p-4 md:col-span-2 sm:p-5">
                {selectedSeq ? (
                  <div className="space-y-4">
                    <div className="border-b pb-3">
                      <h3 className="text-sm font-bold text-slate-900">{selectedSeq.company_name}</h3>
                      <p className="text-xs text-slate-500">{selectedSeq.recipient_email} · {selectedSeq.country}</p>
                    </div>
                    {selectedSeq.messages?.map((m) => {
                      const isEditing = editingMsgId === m.id;
                      const editable = m.status === "draft" || m.status === "approved";
                      return (
                        <div key={m.id} className="rounded-xl border border-slate-200 p-4">
                          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                            <span className="font-bold text-[#1B365D]">
                              {m.direction === "inbound" ? "INBOUND REPLY" : `Touch ${m.touch_number} of ${selectedSeq.max_touches}`}
                            </span>
                            <div className="flex items-center gap-2">
                              {m.model_used ? <span className="rounded bg-teal-50 px-1.5 py-0.5 font-mono text-[10px] text-[#0F766E]">{m.model_used}</span> : null}
                              <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-slate-600">{m.status}</span>
                              {editable && !isEditing ? (
                                <button
                                  onClick={() => {
                                    setEditingMsgId(m.id);
                                    setEditSubject(m.subject);
                                    setEditBody(m.body_text);
                                  }}
                                  className="inline-flex items-center gap-1 rounded border px-2 py-0.5 font-medium hover:bg-slate-50"
                                >
                                  <Edit3 className="h-3 w-3" /> Edit
                                </button>
                              ) : null}
                            </div>
                          </div>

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
                                rows={7}
                                value={editBody}
                                onChange={(e) => setEditBody(e.target.value)}
                                className="w-full rounded-lg border px-3 py-2 font-sans text-xs"
                              />
                              <div className="flex justify-end gap-2">
                                <button onClick={() => setEditingMsgId(null)} className="rounded border px-3 py-1">Cancel</button>
                                <button
                                  onClick={() => void handleSaveDraft(m.id)}
                                  disabled={busy}
                                  className="inline-flex items-center gap-1 rounded bg-[#0F766E] px-3 py-1 font-semibold text-white"
                                >
                                  <Save className="h-3 w-3" /> Save Draft
                                </button>
                              </div>
                            </div>
                          ) : (
                            <>
                              <p className="mt-2 text-xs font-semibold text-slate-900">{m.subject}</p>
                              <p className="mt-1.5 whitespace-pre-wrap text-xs leading-relaxed text-slate-600">{m.body_text}</p>
                            </>
                          )}
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <p className="text-xs text-slate-500">Select a buyer on the left to inspect their 5-step sequence.</p>
                )}
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </main>
  );
}
