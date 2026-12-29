// frontend/app/inbox/page.tsx
"use client";

import { useCallback, useEffect, useState } from "react";
import { Inbox, MessageSquareReply, ShieldBan } from "lucide-react";
import PasscodeInput from "@/components/PasscodeInput";
import { getStoredPasscode } from "@/lib/api";
import {
  type OutreachSequence,
  fetchInboxThreads,
  fetchSuppression,
  simulateDemoReply,
} from "@/lib/v2-api";

export default function InboxHistoryPage() {
  const [threads, setThreads] = useState<OutreachSequence[]>([]);
  const [suppression, setSuppression] = useState<{ id: number; value: string; reason: string }[]>([]);
  const [filterStatus, setFilterStatus] = useState("");
  const [passcode, setPasscode] = useState("");
  const [msg, setMsg] = useState("");

  useEffect(() => {
    setPasscode(getStoredPasscode());
  }, []);

  const load = useCallback(async () => {
    try {
      const [tRes, sRes] = await Promise.all([
        fetchInboxThreads(filterStatus),
        fetchSuppression(),
      ]);
      setThreads(tRes.items);
      setSuppression(sRes.items);
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Could not load outreach history.");
    }
  }, [filterStatus]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSimReply = async (seqId: number, optOut = false) => {
    setMsg("");
    try {
      const body = optOut
        ? "Please unsubscribe and remove me from your list."
        : "Thanks — please share your COA and CFR quote for 20ft FCL.";
      const res = await simulateDemoReply(seqId, body, passcode);
      setMsg(`Simulated reply on #${seqId} -> status=${res.status} (opt_out=${res.opt_out_detected})`);
      await load();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Simulation failed.");
    }
  };

  return (
    <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-xl font-bold text-slate-900">
            <Inbox className="h-5 w-5 text-[#0F766E]" />
            Outreach History &amp; Reply Tracker
          </h1>
          <p className="text-xs text-slate-500">
            Full audit trail of sent touches, scheduled gaps, inbound replies, auto-stop reasons &amp; global suppression list.
          </p>
        </div>
        <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:items-center">
          <select value={filterStatus} onChange={(e) => setFilterStatus(e.target.value)} className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs sm:w-auto">
            <option value="">All statuses</option>
            <option value="draft">Draft</option>
            <option value="scheduled">Scheduled</option>
            <option value="waiting_gap">Waiting 2–3 biz days</option>
            <option value="replied">Replied (Stopped)</option>
            <option value="completed_no_reply">Completed 5/5</option>
            <option value="unsubscribed">Unsubscribed</option>
            <option value="bounced">Bounced</option>
          </select>
          <PasscodeInput value={passcode} onChange={setPasscode} placeholder="Passcode" />
        </div>
      </div>

      {msg ? <div className="rounded-lg border bg-white px-4 py-2 text-xs text-slate-700">{msg}</div> : null}

      <div className="space-y-4">
        {threads.length === 0 ? (
          <div className="rounded-xl border bg-white p-8 text-center text-xs text-slate-500">
            No outreach threads yet. Enroll buyers from the Outreach tab to inspect full timelines here.
          </div>
        ) : (
          threads.map((t) => (
            <div key={t.id} className="rounded-xl border border-slate-200 bg-white p-5">
              <div className="flex flex-wrap items-start justify-between gap-2 border-b pb-3">
                <div>
                  <h2 className="text-sm font-bold text-slate-900">
                    {t.company_name} <span className="font-normal text-slate-500">· {t.country}</span>
                  </h2>
                  <p className="text-[11px] text-slate-600">{t.recipient_email}</p>
                  <p className="mt-1 text-[11px] font-medium text-teal-700">
                    Status: {t.status} · Touch {t.current_touch}/{t.max_touches}
                    {t.next_send_at ? ` · Next send: ${new Date(t.next_send_at).toLocaleString()}` : ""}
                    {t.stop_reason ? ` · ${t.stop_reason}` : ""}
                  </p>
                </div>
                {["scheduled", "waiting_gap"].includes(t.status) ? (
                  <div className="flex gap-2">
                    <button
                      onClick={() => void handleSimReply(t.id, false)}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100"
                    >
                      <MessageSquareReply className="h-3.5 w-3.5" />
                      Simulate Reply
                    </button>
                    <button
                      onClick={() => void handleSimReply(t.id, true)}
                      className="inline-flex items-center gap-1 rounded-lg bg-rose-50 px-2.5 py-1 text-[11px] font-semibold text-rose-800 hover:bg-rose-100"
                    >
                      Simulate Opt-Out
                    </button>
                  </div>
                ) : null}
              </div>
              <div className="mt-3 space-y-2">
                {t.messages?.map((m) => (
                  <div
                    key={m.id}
                    className={`rounded-lg border p-3 text-xs ${
                      m.direction === "inbound"
                        ? "border-emerald-200 bg-emerald-50/60"
                        : m.status === "cancelled"
                          ? "border-slate-100 bg-slate-50 opacity-55"
                          : "border-slate-200 bg-white"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[10.5px] text-slate-500">
                      <span className="font-semibold uppercase">
                        {m.direction === "inbound" ? "INBOUND REPLY" : `Touch ${m.touch_number} (${m.provider})`}
                      </span>
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-700">{m.status}</span>
                    </div>
                    <p className="mt-1 font-semibold text-slate-900">{m.subject}</p>
                    <p className="mt-1 whitespace-pre-wrap text-[11px] text-slate-600">{m.body_text}</p>
                  </div>
                ))}
              </div>
            </div>
          ))
        )}
      </div>

      <div className="rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="flex items-center gap-1.5 text-sm font-bold text-slate-900">
          <ShieldBan className="h-4 w-4 text-rose-600" />
          Global Suppression List ({suppression.length})
        </h2>
        {suppression.length === 0 ? (
          <p className="mt-2 text-xs text-slate-500">No suppressed emails or domains.</p>
        ) : (
          <div className="mt-2 space-y-1 text-xs">
            {suppression.map((s) => (
              <p key={s.id} className="text-slate-700">
                <span className="font-mono font-semibold">{s.value}</span> — {s.reason}
              </p>
            ))}
          </div>
        )}
      </div>
    </main>
  );
}
