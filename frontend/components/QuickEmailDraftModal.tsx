// frontend/components/QuickEmailDraftModal.tsx
"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowUpRight,
  CheckCircle2,
  Loader2,
  Lock,
  Mail,
  Send,
  Wand2,
  X,
} from "lucide-react";
import { getStoredPasscode } from "@/lib/api";
import {
  type EmailProviderStatus,
  type QuickEmailDraftResponse,
  fetchEmailProviderStatus,
  fetchQuickEmailDraftApi,
  sendSingleBuyerEmailApi,
} from "@/lib/v2-api";
import PasscodeInput from "./PasscodeInput";
import CopyButton from "./shell/CopyButton";
import { ConfirmDialog } from "./shell/PagePrimitives";
import { useToast } from "./shell/ToastProvider";
import { useBodyScrollLock } from "./shell/useBodyScrollLock";

type DraftAngle = "standard" | "shorter" | "direct" | "sample";

const ANGLE_OPTIONS: { id: DraftAngle; label: string }[] = [
  { id: "standard", label: "Standard Intro" },
  { id: "shorter", label: "Shorter" },
  { id: "sample", label: "Sample & COA" },
  { id: "direct", label: "Direct Offer" },
];

export default function QuickEmailDraftModal({
  buyer,
  onClose,
  onSent,
}: {
  buyer: { id: number; company_name: string; country: string; email?: string } | null;
  onClose: () => void;
  onSent?: () => void;
}) {
  useBodyScrollLock(Boolean(buyer));
  const { notify } = useToast();
  const [angle, setAngle] = useState<DraftAngle>("standard");
  const [touchNum, setTouchNum] = useState(1);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [meta, setMeta] = useState<QuickEmailDraftResponse | null>(null);
  const [provider, setProvider] = useState<EmailProviderStatus | null>(null);
  const [passcode, setPasscode] = useState("");
  const [dryRun, setDryRun] = useState(false);
  const [confirmSendOpen, setConfirmSendOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [aiBusy, setAiBusy] = useState(false);
  const [sending, setSending] = useState(false);
  const [sentInfo, setSentInfo] = useState<string>("");
  const [errorMsg, setErrorMsg] = useState("");

  useEffect(() => {
    if (!buyer) return;
    let active = true;
    const t = window.setTimeout(() => {
      setPasscode(getStoredPasscode());
      setSentInfo("");
      setLoading(true);
      setErrorMsg("");
    }, 0);
    fetchEmailProviderStatus()
      .then((st) => {
        if (active) setProvider(st);
      })
      .catch(() => {});
    fetchQuickEmailDraftApi(buyer.id, {
      touch_number: touchNum,
      angle,
      use_llm: false,
    })
      .then((res) => {
        if (!active) return;
        setMeta(res);
        setSubject(res.subject);
        setBody(res.body_text);
      })
      .catch((err) => {
        if (!active) return;
        setErrorMsg(err instanceof Error ? err.message : "Could not load email draft.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
      window.clearTimeout(t);
    };
  }, [buyer, angle, touchNum]);

  if (!buyer) return null;

  const handleAiGenerate = async () => {
    setAiBusy(true);
    setErrorMsg("");
    try {
      const res = await fetchQuickEmailDraftApi(buyer.id, {
        touch_number: touchNum,
        angle,
        use_llm: true,
      });
      setMeta(res);
      setSubject(res.subject);
      setBody(res.body_text);
      notify(
        res.model_used.startsWith("template")
          ? "AI busy — refreshed using personalized industry template."
          : `Generated with ${res.model_used}!`,
        "success"
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : "AI generation failed.";
      setErrorMsg(msg);
      notify(msg, "error");
    } finally {
      setAiBusy(false);
    }
  };

  const handleConfirmSend = async () => {
    setConfirmSendOpen(false);
    const toEmail = (meta?.to_email || buyer.email || "").trim();
    setSending(true);
    setErrorMsg("");
    setSentInfo("");
    try {
      const res = await sendSingleBuyerEmailApi(
        buyer.id,
        { to_email: toEmail, subject, body_text: body, dry_run: dryRun },
        passcode
      );
      const label = res.dry_run
        ? `Dry-run simulated to ${res.to_email}`
        : `Sent live via Brevo to ${res.to_email}`;
      setSentInfo(label);
      notify(label, "success");
      onSent?.();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Send failed.";
      setErrorMsg(msg);
      notify(msg, "error");
    } finally {
      setSending(false);
    }
  };

  const toEmail = meta?.to_email || buyer.email || "";
  const mailtoUrl = `mailto:${encodeURIComponent(toEmail)}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
  const fullEmail = `To: ${toEmail || "(missing)"}\nSubject: ${subject}\n\n${body}`;
  const score = meta?.quality?.score ?? null;
  const risk = meta?.quality?.spam_risk ?? "low";
  const canSend = Boolean(passcode.trim() && toEmail && subject.trim() && body.trim() && !sending && !loading);

  return (
    <div
      className="fixed inset-0 z-[65] flex items-center justify-center bg-slate-900/55 p-3 sm:p-5"
      onClick={() => !sending && onClose()}
    >
      <div
        className="flex max-h-[92vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-slate-200 px-4 py-3.5 sm:px-5">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#1B365D]/10 text-[#1B365D]">
              <Mail className="h-4 w-4" />
            </span>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="truncate text-sm font-bold text-slate-900">
                  {buyer.company_name}
                </h2>
                {provider ? (
                  <span
                    className={`rounded-full px-2 py-0.5 text-[9.5px] font-bold ${
                      provider.brevo_configured
                        ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200"
                        : "bg-amber-50 text-amber-800 ring-1 ring-amber-200"
                    }`}
                  >
                    {provider.brevo_configured ? "Brevo Ready" : "Brevo Config Missing"}
                  </span>
                ) : null}
              </div>
              <p className="truncate text-[11px] text-slate-500">
                {buyer.country} · Instant Outreach Draft &amp; Password-Gated Send
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={sending}
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-40"
            aria-label="Close"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Angle & Touch Selector + AI Generate */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50/70 px-4 py-2.5 sm:px-5">
          <div className="flex flex-wrap items-center gap-1.5">
            {ANGLE_OPTIONS.map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setAngle(opt.id)}
                className={`rounded-full px-2.5 py-1 text-[10.5px] font-semibold transition ${
                  angle === opt.id
                    ? "bg-[#1B365D] text-white"
                    : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                }`}
              >
                {opt.label}
              </button>
            ))}
            <select
              aria-label="Email step"
              value={touchNum}
              onChange={(e) => setTouchNum(Number(e.target.value))}
              className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[10.5px] font-semibold text-slate-700"
            >
              <option value={1}>Email 1 (Intro)</option>
              <option value={2}>Email 2 (Follow-up)</option>
              <option value={3}>Email 3 (Specs/COA)</option>
              <option value={4}>Email 4 (Trial FCL)</option>
              <option value={5}>Email 5 (Break-up)</option>
            </select>
          </div>
          <button
            type="button"
            onClick={() => void handleAiGenerate()}
            disabled={aiBusy || loading || sending}
            className="inline-flex items-center gap-1.5 rounded-lg bg-gradient-to-r from-[#1B365D] to-[#0F766E] px-3 py-1.5 text-[11px] font-semibold text-white shadow-xs transition hover:opacity-95 disabled:opacity-60"
          >
            {aiBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Wand2 className="h-3.5 w-3.5" />}
            {aiBusy ? "Generating…" : "AI Generate"}
          </button>
        </div>

        {/* Scrollable Body */}
        <div className="flex-1 space-y-3 overflow-y-auto overscroll-contain px-4 py-4 sm:px-5">
          {errorMsg ? (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[11.5px] text-rose-700">
              {errorMsg}
            </div>
          ) : null}
          {sentInfo ? (
            <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-[11.5px] font-semibold text-emerald-800">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
              {sentInfo}
            </div>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2 text-[11.5px]">
            <div className="flex min-w-0 items-center gap-2">
              <span className="font-semibold text-slate-500">To:</span>
              <span className="truncate font-medium text-slate-900">
                {toEmail || "No email on file"}
              </span>
              {toEmail ? <CopyButton value={toEmail} iconOnly title="Copy recipient email" /> : null}
            </div>
            {score !== null ? (
              <span
                className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-bold ${
                  risk === "low"
                    ? "bg-emerald-50 text-emerald-700"
                    : risk === "medium"
                      ? "bg-amber-50 text-amber-800"
                      : "bg-rose-50 text-rose-700"
                }`}
              >
                <CheckCircle2 className="h-3 w-3" />
                Quality {score}/100 · {risk} spam risk
              </span>
            ) : null}
          </div>

          {loading ? (
            <div className="space-y-3">
              <div className="h-9 animate-pulse rounded-lg bg-slate-100" />
              <div className="h-44 animate-pulse rounded-lg bg-slate-100" />
            </div>
          ) : (
            <>
              <div>
                <div className="mb-1 flex items-center justify-between">
                  <label className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-500">
                    Subject
                  </label>
                  <CopyButton value={subject} label="Copy Subject" />
                </div>
                <input
                  value={subject}
                  onChange={(e) => setSubject(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-900 focus:border-[#0F766E] focus:outline-none"
                />
              </div>

              <div>
                <div className="mb-1 flex items-center justify-between">
                  <label className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-500">
                    Email Body ({body.trim() ? body.trim().split(/\s+/).length : 0} words)
                  </label>
                  <span className="font-mono text-[10px] text-slate-400">
                    {meta?.model_used || "template"}
                  </span>
                </div>
                <textarea
                  value={body}
                  onChange={(e) => setBody(e.target.value)}
                  rows={10}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2.5 text-xs leading-relaxed text-slate-800 focus:border-[#0F766E] focus:outline-none"
                />
              </div>

              {meta?.quality?.warnings?.length ? (
                <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900">
                  {meta.quality.warnings.map((w, i) => (
                    <p key={i}>• {w}</p>
                  ))}
                </div>
              ) : null}
            </>
          )}
        </div>

        {/* Send Controls Footer */}
        <div className="space-y-2.5 border-t border-slate-200 bg-slate-50/80 px-4 py-3 sm:px-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1 text-[10.5px] font-semibold text-slate-600">
                <Lock className="h-3 w-3 text-[#0F766E]" /> Password:
              </span>
              <PasscodeInput value={passcode} onChange={setPasscode} placeholder="Required to send" />
              <label className="inline-flex cursor-pointer items-center gap-1 text-[11px] text-slate-600">
                <input
                  type="checkbox"
                  checked={dryRun}
                  onChange={(e) => setDryRun(e.target.checked)}
                  className="accent-[#0F766E]"
                />
                Dry run
              </label>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <a
                href={mailtoUrl}
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
              >
                Mail App
              </a>
              <button
                type="button"
                disabled={!canSend}
                onClick={() => setConfirmSendOpen(true)}
                title={!passcode.trim() ? "Enter password to enable sending" : "Send email via Brevo"}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#0F766E] px-3.5 py-1.5 text-[11.5px] font-semibold text-white shadow-xs transition hover:bg-[#0b5c56] disabled:cursor-not-allowed disabled:opacity-45"
              >
                {sending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
                {dryRun ? "Simulate Send" : "Send via Brevo"}
              </button>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/70 pt-2 text-[11px]">
            <Link
              href="/outreach"
              className="inline-flex items-center gap-1 font-semibold text-[#1B365D] hover:text-[#0F766E] hover:underline"
            >
              Open Outreach Studio <ArrowUpRight className="h-3 w-3" />
            </Link>
            <div className="flex items-center gap-1.5">
              <CopyButton value={body} label="Copy Body" toastMessage="Copied email body" />
              <CopyButton value={fullEmail} label="Copy All" toastMessage="Copied full email draft" />
            </div>
          </div>
        </div>
      </div>

      <ConfirmDialog
        open={confirmSendOpen}
        title={dryRun ? "Simulate Email Send?" : "Send Live Email via Brevo?"}
        message={
          dryRun
            ? `This will run a safe dry-run simulation for ${toEmail} without delivering an external email.`
            : `This will immediately send "${subject}" to ${toEmail} (${buyer.company_name}) using your Brevo account.`
        }
        confirmLabel={dryRun ? "Simulate" : "Send Now"}
        busy={sending}
        onCancel={() => setConfirmSendOpen(false)}
        onConfirm={() => void handleConfirmSend()}
      />
    </div>
  );
}
