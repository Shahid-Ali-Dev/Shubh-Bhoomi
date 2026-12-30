// frontend/components/BulkSendModal.tsx
"use client";

import { useEffect, useState } from "react";
import { CheckCircle2, Loader2, Lock, Send, X } from "lucide-react";
import { getStoredPasscode } from "@/lib/api";
import {
  type DbBuyerItem,
  type EmailProviderStatus,
  bulkSendBuyersEmailApi,
  fetchEmailProviderStatus,
} from "@/lib/v2-api";
import PasscodeInput from "./PasscodeInput";
import { ConfirmDialog } from "./shell/PagePrimitives";
import { useToast } from "./shell/ToastProvider";
import { useBodyScrollLock } from "./shell/useBodyScrollLock";

export default function BulkSendModal({
  open,
  buyers,
  onClose,
  onComplete,
}: {
  open: boolean;
  buyers: DbBuyerItem[];
  onClose: () => void;
  onComplete?: () => void;
}) {
  useBodyScrollLock(open);
  const { notify } = useToast();
  const [passcode, setPasscode] = useState("");
  const [angle, setAngle] = useState<"standard" | "shorter" | "direct">("standard");
  const [dryRun, setDryRun] = useState(false);
  const [provider, setProvider] = useState<EmailProviderStatus | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [sending, setSending] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [result, setResult] = useState<{
    total: number;
    sent: number;
    skipped_no_email: number;
    skipped_suppressed: number;
    failed: number;
    dry_run: boolean;
    provider: string;
    results: { buyer_id: number; company: string; email?: string; status: string; error?: string }[];
  } | null>(null);

  useEffect(() => {
    if (!open) return;
    let active = true;
    const t = window.setTimeout(() => {
      setPasscode(getStoredPasscode());
      setErrorMsg("");
      setResult(null);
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

  const limitedBuyers = buyers.slice(0, 50);
  const withEmailCount = limitedBuyers.filter((b) => Boolean(b.email?.trim())).length;
  const missingEmailCount = limitedBuyers.length - withEmailCount;

  const handleBulkSend = async () => {
    setConfirmOpen(false);
    setSending(true);
    setErrorMsg("");
    try {
      const res = await bulkSendBuyersEmailApi(
        {
          buyer_ids: limitedBuyers.map((b) => b.id),
          angle,
          dry_run: dryRun,
        },
        passcode
      );
      setResult(res);
      notify(
        `${res.dry_run ? "Simulated" : "Sent"} ${res.sent} email(s) · ${res.skipped_no_email + res.skipped_suppressed} skipped · ${res.failed} failed`,
        res.failed > 0 ? "warning" : "success"
      );
      onComplete?.();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Bulk send failed.";
      setErrorMsg(msg);
      notify(msg, "error");
    } finally {
      setSending(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[65] flex items-center justify-center bg-slate-900/55 p-3 sm:p-5"
      onClick={() => !sending && onClose()}
    >
      <div
        className="flex max-h-[90vh] w-full max-w-xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-slate-200 px-5 py-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-sm font-bold text-slate-900 sm:text-base">
                Bulk Send via Brevo ({limitedBuyers.length} selected)
              </h2>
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
              Password required · Suppressed emails skipped automatically · Max 50 buyers per click.
            </p>
          </div>
          <button
            type="button"
            disabled={sending}
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto overscroll-contain p-5 text-xs">
          {buyers.length > 50 ? (
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900">
              Only the first <strong>50</strong> of {buyers.length} selected leads will be included in this batch.
            </div>
          ) : null}

          <div className="grid grid-cols-3 gap-2 rounded-xl bg-slate-50 p-3 text-center">
            <div>
              <p className="text-lg font-bold text-[#1B365D] tabular-nums">{limitedBuyers.length}</p>
              <p className="text-[10px] text-slate-500">Selected</p>
            </div>
            <div>
              <p className="text-lg font-bold text-emerald-700 tabular-nums">{withEmailCount}</p>
              <p className="text-[10px] text-slate-500">Ready to Send</p>
            </div>
            <div>
              <p className="text-lg font-bold text-amber-700 tabular-nums">{missingEmailCount}</p>
              <p className="text-[10px] text-slate-500">No Email (Skip)</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] font-semibold text-slate-600">Style:</span>
            {(["standard", "shorter", "direct"] as const).map((a) => (
              <button
                key={a}
                type="button"
                disabled={sending}
                onClick={() => setAngle(a)}
                className={`rounded-full px-3 py-1 text-[11px] font-semibold capitalize transition ${
                  angle === a
                    ? "bg-[#1B365D] text-white"
                    : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                }`}
              >
                {a}
              </button>
            ))}
            <label className="ml-auto inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-600">
              <input
                type="checkbox"
                checked={dryRun}
                disabled={sending}
                onChange={(e) => setDryRun(e.target.checked)}
                className="accent-[#0F766E]"
              />
              Dry run (test only)
            </label>
          </div>

          {errorMsg ? (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-rose-700">
              {errorMsg}
            </div>
          ) : null}

          {result ? (
            <div className="space-y-2 rounded-xl border border-emerald-200 bg-emerald-50/70 p-3.5">
              <div className="flex items-center gap-2 font-bold text-emerald-900">
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                {result.dry_run ? "Dry Run Complete" : "Bulk Send Complete"} ({result.sent} sent · {result.skipped_no_email + result.skipped_suppressed} skipped · {result.failed} failed)
              </div>
              <div className="max-h-40 space-y-1 overflow-y-auto text-[11px]">
                {result.results.map((r) => (
                  <div key={r.buyer_id} className="flex items-center justify-between gap-2 rounded bg-white px-2.5 py-1">
                    <span className="truncate font-medium text-slate-800">{r.company}</span>
                    <span
                      className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                        r.status === "sent"
                          ? "bg-emerald-50 text-emerald-700"
                          : r.status === "failed"
                            ? "bg-rose-50 text-rose-700"
                            : "bg-slate-100 text-slate-600"
                      }`}
                    >
                      {r.status}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          ) : null}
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
              {result ? "Done" : "Cancel"}
            </button>
            <button
              type="button"
              disabled={sending || !passcode.trim() || withEmailCount === 0}
              onClick={() => setConfirmOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#0F766E] px-4 py-2 text-xs font-semibold text-white hover:bg-[#0b5c56] disabled:cursor-not-allowed disabled:opacity-45"
            >
              {sending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
              {dryRun ? `Simulate (${withEmailCount})` : `Send ${withEmailCount} via Brevo`}
            </button>
          </div>
        </div>
      </div>

      <ConfirmDialog
        open={confirmOpen}
        title={dryRun ? "Simulate Bulk Send?" : `Send ${withEmailCount} Live Emails via Brevo?`}
        message={
          dryRun
            ? `This will safely simulate personalized Touch-1 drafts for ${withEmailCount} selected buyer(s).`
            : `This will immediately send personalized Touch-1 emails to ${withEmailCount} buyer(s) via Brevo. Suppressed recipients are skipped automatically.`
        }
        confirmLabel={dryRun ? "Simulate" : "Send Now"}
        busy={sending}
        onCancel={() => setConfirmOpen(false)}
        onConfirm={() => void handleBulkSend()}
      />
    </div>
  );
}
