// frontend/components/TestEmailModal.tsx
"use client";

import { useEffect, useState } from "react";
import { CheckCircle2, Loader2, Lock, MailCheck, Send, X } from "lucide-react";
import { getStoredPasscode } from "@/lib/api";
import {
  type EmailProviderStatus,
  fetchEmailProviderStatus,
  sendBrevoTestEmailApi,
} from "@/lib/v2-api";
import PasscodeInput from "./PasscodeInput";
import { useToast } from "./shell/ToastProvider";
import { useBodyScrollLock } from "./shell/useBodyScrollLock";

const DEFAULT_TEST_EMAIL = "alishahid555443@gmail.com";

export default function TestEmailModal({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  useBodyScrollLock(open);
  const { notify } = useToast();
  const [toEmail, setToEmail] = useState(DEFAULT_TEST_EMAIL);
  const [subject, setSubject] = useState("Test — Shubh Bhoomi Brevo Connection");
  const [bodyText, setBodyText] = useState(
    "Hi Shahid,\n\nThis is a live test email sent from Shubh Bhoomi Exports via Brevo.\n\nIf you see this in your inbox, your API key, verified sender, and paragraph formatting are working properly.\n\nBest,\nExport Sales Team · Shubh Bhoomi Exports"
  );
  const [passcode, setPasscode] = useState("");
  const [dryRun, setDryRun] = useState(false);
  const [provider, setProvider] = useState<EmailProviderStatus | null>(null);
  const [sending, setSending] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [resultMsg, setResultMsg] = useState("");

  useEffect(() => {
    if (!open) return;
    let active = true;
    const t = window.setTimeout(() => {
      setPasscode(getStoredPasscode());
      setErrorMsg("");
      setResultMsg("");
    }, 0);
    fetchEmailProviderStatus()
      .then((st) => {
        if (active) setProvider(st);
      })
      .catch(() => {});
    return () => {
      active = false;
      window.clearTimeout(t);
    };
  }, [open]);

  if (!open) return null;

  const handleSendTest = async (e: React.FormEvent) => {
    e.preventDefault();
    setSending(true);
    setErrorMsg("");
    setResultMsg("");
    try {
      const res = await sendBrevoTestEmailApi(
        { to_email: toEmail.trim(), subject: subject.trim(), body_text: bodyText, dry_run: dryRun },
        passcode
      );
      const msg = res.dry_run
        ? `Dry-run OK for ${res.to_email} (ID: ${res.message_id})`
        : `Sent live via Brevo from ${res.sender_email} → ${res.to_email} (ID: ${res.message_id})`;
      setResultMsg(msg);
      notify(res.dry_run ? "Dry-run test succeeded!" : `Test email sent to ${res.to_email}!`, "success");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Test send failed.";
      setErrorMsg(msg);
      notify(msg, "error");
    } finally {
      setSending(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-900/55 p-3 sm:p-5"
      onClick={() => !sending && onClose()}
    >
      <form
        onSubmit={handleSendTest}
        className="flex max-h-[90vh] w-full max-w-lg flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-slate-200 px-5 py-4">
          <div className="flex items-start gap-2.5">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-teal-50 text-[#0F766E]">
              <MailCheck className="h-4 w-4" />
            </span>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-sm font-bold text-slate-900">Send Brevo Test Email</h2>
                {provider ? (
                  <span
                    className={`rounded-full px-2 py-0.5 text-[9.5px] font-bold ${
                      provider.brevo_configured
                        ? "bg-emerald-50 text-emerald-700"
                        : "bg-amber-50 text-amber-800"
                    }`}
                  >
                    {provider.brevo_configured ? "Brevo Ready" : "Config Missing"}
                  </span>
                ) : null}
              </div>
              <p className="mt-0.5 text-[11px] text-slate-500">
                Verify delivery &amp; formatting from{" "}
                <span className="font-medium text-slate-700">{provider?.sender_email || "your Brevo sender"}</span>.
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={sending}
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto overscroll-contain p-5 text-xs">
          {errorMsg ? (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-rose-700">
              {errorMsg}
            </div>
          ) : null}
          {resultMsg ? (
            <div className="flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 font-medium text-emerald-800">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
              <span className="break-all">{resultMsg}</span>
            </div>
          ) : null}

          <div>
            <label className="mb-1 block font-semibold text-slate-700">Send To</label>
            <input
              type="email"
              required
              value={toEmail}
              onChange={(e) => setToEmail(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 focus:border-[#0F766E] focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1 block font-semibold text-slate-700">Subject</label>
            <input
              required
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 font-medium focus:border-[#0F766E] focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1 block font-semibold text-slate-700">Message</label>
            <textarea
              rows={7}
              required
              value={bodyText}
              onChange={(e) => setBodyText(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 leading-relaxed focus:border-[#0F766E] focus:outline-none"
            />
          </div>
          <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-600">
            <input
              type="checkbox"
              checked={dryRun}
              onChange={(e) => setDryRun(e.target.checked)}
              className="accent-[#0F766E]"
            />
            Dry run (simulate only, don&apos;t actually send)
          </label>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 bg-slate-50 px-5 py-3">
          <div className="flex items-center gap-2">
            <Lock className="h-3.5 w-3.5 text-[#0F766E]" />
            <PasscodeInput value={passcode} onChange={setPasscode} placeholder="Password required" />
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={sending}
              onClick={onClose}
              className="rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Close
            </button>
            <button
              type="submit"
              disabled={sending || !passcode.trim() || !toEmail.trim()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#0F766E] px-4 py-2 text-xs font-semibold text-white hover:bg-[#0b5c56] disabled:cursor-not-allowed disabled:opacity-45"
            >
              {sending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
              {dryRun ? "Simulate Test" : "Send Test Email"}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
