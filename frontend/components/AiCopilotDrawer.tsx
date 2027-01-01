// frontend/components/AiCopilotDrawer.tsx
"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Copy,
  Download,
  ExternalLink,
  FileCode2,
  FileText,
  Globe,
  Loader2,
  RotateCcw,
  Search,
  Send,
  ShieldCheck,
  Cpu,
  Trash2,
  User,
  X,
} from "lucide-react";
import { sendAiChatMessage } from "@/lib/api";
import {
  downloadChatBriefHtml,
  downloadChatBriefMarkdown,
  downloadChatTranscriptJson,
} from "@/lib/downloads";
import type {
  AgentStepTrace,
  BackendStatus,
  ChatMessage,
  SnapshotResponse,
} from "@/lib/types";
import AiMascot from "./AiMascot";
import MarkdownRenderer from "./MarkdownRenderer";
import { useBodyScrollLock } from "./shell/useBodyScrollLock";

interface AiCopilotDrawerProps {
  open: boolean;
  onClose: () => void;
  snapshot: SnapshotResponse | null;
  hsCode?: string;
  backendStatus: BackendStatus;
  onRetryBackend: () => void;
  pendingPrompt: string | null;
  onConsumePendingPrompt: () => void;
  onNotify?: (msg: string) => void;
}

const TOOL_LABELS: Record<string, { label: string; icon: typeof Globe }> = {
  verify_buyer_website: { label: "Website Audit", icon: Globe },
  web_search_verify: { label: "Live Web Search", icon: Search },
  query_un_comtrade: { label: "UN Comtrade API", icon: ShieldCheck },
};

function ToolStepsAccordion({ steps }: { steps: AgentStepTrace[] }) {
  const [expanded, setExpanded] = useState(true);
  if (!steps.length) return null;

  return (
    <div className="mb-2.5 rounded-lg border border-teal-200/80 bg-teal-50/50 text-[11px]">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center justify-between gap-2 px-2.5 py-1.5 font-semibold text-[#0F766E]"
      >
        <span className="inline-flex items-center gap-1.5">
          <ShieldCheck className="h-3.5 w-3.5" />
          Live Agent Verification ({steps.length} check{steps.length === 1 ? "" : "s"})
        </span>
        {expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
      </button>
      {expanded ? (
        <div className="space-y-1 border-t border-teal-200/60 px-2.5 py-2">
          {steps.map((step, i) => {
            const meta = TOOL_LABELS[step.tool] || { label: step.tool, icon: Cpu };
            const Icon = meta.icon;
            return (
              <div key={i} className="flex items-start gap-1.5 text-slate-700">
                {step.ok ? (
                  <CheckCircle2 className="mt-0.5 h-3 w-3 shrink-0 text-emerald-600" />
                ) : (
                  <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0 text-amber-600" />
                )}
                <Icon className="mt-0.5 h-3 w-3 shrink-0 text-slate-400" />
                <div className="min-w-0 flex-1">
                  <span className="font-semibold text-slate-800">{meta.label}:</span>{" "}
                  <span className="break-words">{step.summary}</span>
                </div>
              </div>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}

export default function AiCopilotDrawer({
  open,
  onClose,
  snapshot,
  hsCode = "",
  backendStatus,
  onRetryBackend,
  pendingPrompt,
  onConsumePendingPrompt,
  onNotify,
}: AiCopilotDrawerProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [exportOpen, setExportOpen] = useState(false);

  const endRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  useBodyScrollLock(open);
  const exportMenuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!exportOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (exportMenuRef.current && !exportMenuRef.current.contains(e.target as Node)) {
        setExportOpen(false);
      }
    };
    window.addEventListener("mousedown", onPointerDown);
    return () => window.removeEventListener("mousedown", onPointerDown);
  }, [exportOpen]);

  const sendMessage = useCallback(
    async (rawText: string) => {
      const trimmed = rawText.trim();
      if (!trimmed || sending) return;
      if (backendStatus !== "ready") {
        setError("Backend is offline or still waking. Wait for API Online status before sending.");
        return;
      }

      setError("");
      const userMsg: ChatMessage = {
        id: `u-${Date.now()}`,
        role: "user",
        content: trimmed,
        timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      };

      const historyForApi = messages.slice(-10).map((m) => ({
        role: m.role,
        content: m.content,
      }));

      setMessages((prev) => [...prev, userMsg]);
      setInput("");
      setSending(true);

      try {
        const res = await sendAiChatMessage({
          message: trimmed,
          hs_code: hsCode || snapshot?.hs_code || "",
          history: historyForApi,
          snapshot_context: snapshot,
        });
        const assistantMsg: ChatMessage = {
          id: `a-${Date.now()}`,
          role: "assistant",
          content: res.reply,
          model_used: res.model_used,
          tool_steps: res.tool_steps,
          sources_used: res.sources_used,
          timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
        };
        setMessages((prev) => [...prev, assistantMsg]);
      } catch (err) {
        setError(err instanceof Error ? err.message : "AI Copilot failed to respond.");
      } finally {
        setSending(false);
      }
    },
    [backendStatus, hsCode, messages, sending, snapshot]
  );

  // Consume external quick-prompts (from BuyersTable / MarketCards) asynchronously
  useEffect(() => {
    if (!open || !pendingPrompt) return;
    const promptToUse = pendingPrompt;
    let active = true;
    const timer = setTimeout(() => {
      if (!active) return;
      onConsumePendingPrompt();
      if (backendStatus === "ready" && !sending) {
        void sendMessage(promptToUse);
      } else {
        setInput(promptToUse);
      }
    }, 0);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [open, pendingPrompt, backendStatus, sending, onConsumePendingPrompt, sendMessage]);

  useEffect(() => {
    if (open) {
      endRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [open, messages.length, sending]);

  useEffect(() => {
    if (!open) return;
    const timer = setTimeout(() => inputRef.current?.focus(), 120);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  if (!open) return null;

  const firstBuyer = snapshot?.buyers?.[0];
  const firstMarket = snapshot?.markets?.[0];
  const quickPrompts = [
    firstBuyer
      ? `Verify ${firstBuyer.company_name}'s website live and check if their email/phone is active`
      : "Verify our top 3 buyers' websites & contact emails live",
    firstMarket
      ? `Break down ${firstMarket.country}'s supplier share and how Shubh Bhoomi can win share from India`
      : "Compare target markets and rank the best #1 entry strategy",
    "Draft a concise B2B export email & WhatsApp pitch for our highest-fit buyer",
    "Check UN Comtrade 2024 imports for Borax (HS 2840) in Kenya",
  ];

  async function copyReply(id: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      onNotify?.("Copied AI response to clipboard.");
      setTimeout(() => setCopiedId((c) => (c === id ? null : c)), 1800);
    } catch {
      onNotify?.("Clipboard permission denied.");
    }
  }

  const activeProd = snapshot?.active_product || "Active Dataset";

  const mascotMood = sending
    ? "thinking"
    : backendStatus === "ready"
      ? "online"
      : backendStatus === "checking"
        ? "thinking"
        : "offline";

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/50"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <aside
        role="dialog"
        aria-modal="true"
        aria-label="Bhoomi AI Trade Copilot"
        className="flex h-[100dvh] w-full flex-col overflow-hidden border-l border-slate-200 bg-white shadow-2xl sm:max-w-xl"
      >
        {/* Header */}
        <div className="flex shrink-0 items-start justify-between gap-2.5 border-b border-slate-200 bg-gradient-to-r from-[#1B365D] to-[#0F766E] px-4 py-3.5 text-white sm:px-5 sm:py-4">
          <div className="flex min-w-0 items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white/15 p-1 ring-1 ring-white/25">
              <AiMascot size="sm" mood={mascotMood} />
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-sm font-bold tracking-tight">
                  Bhoomi AI Copilot
                </h2>
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                    backendStatus === "ready"
                      ? "bg-emerald-400/20 text-emerald-100 ring-1 ring-emerald-300/40"
                      : backendStatus === "checking"
                        ? "bg-amber-400/20 text-amber-100 ring-1 ring-amber-300/40"
                        : "bg-white/15 text-slate-200"
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      backendStatus === "ready"
                        ? "bg-emerald-300"
                        : backendStatus === "checking"
                          ? "animate-pulse bg-amber-300"
                          : "bg-slate-300"
                    }`}
                  />
                  {backendStatus === "ready"
                    ? "Agent Ready"
                    : backendStatus === "checking"
                      ? "Waking API..."
                      : "API Offline"}
                </span>
              </div>
              <p className="mt-0.5 truncate text-[11px] text-white/80">
                {snapshot
                  ? `${snapshot.markets.length} markets · ${snapshot.buyers.length} buyers · ${snapshot.active_product}`
                  : "Waiting for dashboard snapshot..."}
              </p>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1">
            {messages.length > 0 ? (
              <>
                <div ref={exportMenuRef} className="relative">
                  <button
                    type="button"
                    onClick={() => setExportOpen((v) => !v)}
                    title="Download conversation brief"
                    className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-[11px] font-medium text-white/90 transition hover:bg-white/15 hover:text-white"
                  >
                    <Download className="h-3.5 w-3.5" />
                    <span className="hidden sm:inline">Save</span>
                    <ChevronDown className="h-3 w-3" />
                  </button>
                  {exportOpen ? (
                    <div className="absolute right-0 z-50 mt-1.5 w-52 overflow-hidden rounded-xl border border-slate-200 bg-white py-1 text-slate-800 shadow-xl">
                      <button
                        type="button"
                        onClick={() => {
                          setExportOpen(false);
                          downloadChatBriefMarkdown(messages, activeProd);
                          onNotify?.("Downloaded AI brief (.md).");
                        }}
                        className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs font-medium hover:bg-slate-50"
                      >
                        <FileText className="h-3.5 w-3.5 text-[#1B365D]" />
                        Markdown Brief (.md)
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setExportOpen(false);
                          downloadChatBriefHtml(messages, activeProd);
                          onNotify?.("Downloaded printable HTML brief (.html).");
                        }}
                        className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs font-medium hover:bg-slate-50"
                      >
                        <Globe className="h-3.5 w-3.5 text-[#0F766E]" />
                        Printable Report (.html)
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setExportOpen(false);
                          downloadChatTranscriptJson(messages, activeProd);
                          onNotify?.("Downloaded JSON transcript (.json).");
                        }}
                        className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs font-medium hover:bg-slate-50"
                      >
                        <FileCode2 className="h-3.5 w-3.5 text-violet-700" />
                        Structured JSON (.json)
                      </button>
                    </div>
                  ) : null}
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setMessages([]);
                    setError("");
                  }}
                  title="Clear chat"
                  className="rounded-lg p-1.5 text-white/85 transition hover:bg-white/15 hover:text-white"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </>
            ) : null}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close Bhoomi AI Copilot"
              className="rounded-lg p-1.5 text-white/85 transition hover:bg-white/15 hover:text-white"
            >
              <X className="h-4.5 w-4.5" />
            </button>
          </div>
        </div>

        {/* Backend Offline Notice */}
        {backendStatus !== "ready" ? (
          <div className="flex items-center justify-between gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-900 sm:px-5">
            <span className="min-w-0 flex-1">
              {backendStatus === "checking"
                ? "Waking FastAPI backend (Render free tier can take 30–60s)..."
                : "Backend is offline. Wake the API to chat and run live verification."}
            </span>
            {backendStatus === "sleeping" ? (
              <button
                type="button"
                onClick={onRetryBackend}
                className="inline-flex shrink-0 items-center gap-1 rounded-md bg-amber-900 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-amber-800"
              >
                <RotateCcw className="h-3 w-3" />
                Wake API
              </button>
            ) : null}
          </div>
        ) : null}

        {/* Messages Area (GPU-smooth independent scroll) */}
        <div
          className="min-h-0 flex-1 overflow-y-auto overscroll-contain bg-slate-50/70 px-3.5 py-4 sm:px-5"
          style={{ WebkitOverflowScrolling: "touch" }}
        >
          {messages.length === 0 ? (
            <div className="space-y-4">
              <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs sm:p-5">
                <div className="flex items-start gap-3.5">
                  <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-[#1B365D]/10 to-[#0F766E]/15 p-1.5 ring-1 ring-teal-600/15">
                    <AiMascot size="lg" mood={mascotMood} />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-bold text-slate-900">
                      Hi! I&apos;m Bhoomi, your Export Verification Agent
                    </p>
                    <p className="mt-1 text-xs leading-relaxed text-slate-600">
                      I have every UN Comtrade market, buyer contact, source, and strategy note loaded. Ask me anything — or ask me to{" "}
                      <strong>verify websites live</strong>, <strong>search for contact persons</strong>, or{" "}
                      <strong>query UN Comtrade</strong>.
                    </p>
                  </div>
                </div>
              </div>

              <div>
                <p className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                  Suggested Verification &amp; Strategy Prompts
                </p>
                <div className="grid grid-cols-1 gap-2">
                  {quickPrompts.map((q) => (
                    <button
                      key={q}
                      type="button"
                      disabled={backendStatus !== "ready" || sending}
                      onClick={() => void sendMessage(q)}
                      className="rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-left text-xs font-medium text-slate-700 transition hover:border-[#0F766E]/50 hover:bg-teal-50/40 disabled:cursor-not-allowed disabled:opacity-55"
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              {messages.map((msg) => (
                <div
                  key={msg.id}
                  style={{ contentVisibility: "auto", containIntrinsicSize: "120px" }}
                  className={`flex gap-2 ${msg.role === "user" ? "justify-end" : "justify-start"}`}
                >
                  {msg.role === "assistant" ? (
                    <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-teal-50 p-0.5 ring-1 ring-teal-600/20">
                      <AiMascot size="xs" mood="online" />
                    </div>
                  ) : null}

                  <div
                    className={`max-w-[90%] rounded-2xl px-3.5 py-3 shadow-2xs sm:max-w-[85%] sm:px-4 ${
                      msg.role === "user"
                        ? "bg-[#1B365D] text-xs leading-relaxed text-white"
                        : "border border-slate-200 bg-white text-slate-800"
                    }`}
                  >
                    {msg.role === "assistant" && msg.tool_steps?.length ? (
                      <ToolStepsAccordion steps={msg.tool_steps} />
                    ) : null}

                    {msg.role === "user" ? (
                      <p className="whitespace-pre-wrap">{msg.content}</p>
                    ) : (
                      <MarkdownRenderer content={msg.content} />
                    )}

                    {msg.role === "assistant" && msg.sources_used?.length ? (
                      <div className="mt-2.5 flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-2">
                        <span className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                          Verified URLs:
                        </span>
                        {msg.sources_used.slice(0, 4).map((src) => {
                          let label = src;
                          try {
                            label = new URL(src).hostname.replace(/^www\./, "");
                          } catch {
                            // Keep raw label
                          }
                          return (
                            <a
                              key={src}
                              href={src}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-[10.5px] font-medium text-[#1D4ED8] hover:bg-slate-200"
                              title={src}
                            >
                              {label}
                              <ExternalLink className="h-2.5 w-2.5" />
                            </a>
                          );
                        })}
                      </div>
                    ) : null}

                    {msg.role === "assistant" ? (
                      <div className="mt-2 flex items-center justify-between gap-2 text-[10px] text-slate-400">
                        <span>
                          {msg.model_used || "Bhoomi AI"}
                          {msg.timestamp ? ` · ${msg.timestamp}` : ""}
                        </span>
                        <button
                          type="button"
                          onClick={() => void copyReply(msg.id, msg.content)}
                          className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
                        >
                          {copiedId === msg.id ? (
                            <>
                              <Check className="h-3 w-3 text-emerald-600" />
                              Copied
                            </>
                          ) : (
                            <>
                              <Copy className="h-3 w-3" />
                              Copy
                            </>
                          )}
                        </button>
                      </div>
                    ) : null}
                  </div>

                  {msg.role === "user" ? (
                    <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-slate-200 text-slate-700">
                      <User className="h-3.5 w-3.5" />
                    </div>
                  ) : null}
                </div>
              ))}

              {sending ? (
                <div className="flex items-start gap-2">
                  <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-amber-50 p-0.5 ring-1 ring-amber-500/30">
                    <AiMascot size="xs" mood="thinking" />
                  </div>
                  <div className="inline-flex items-center gap-2 rounded-2xl border border-slate-200 bg-white px-4 py-3 text-xs text-slate-600 shadow-2xs">
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-[#0F766E]" />
                    Bhoomi is checking data &amp; running live verification...
                  </div>
                </div>
              ) : null}

              <div ref={endRef} />
            </div>
          )}
        </div>

        {/* Error + Quick Mode Chips + Composer */}
        <div className="shrink-0 border-t border-slate-200 bg-white px-3.5 py-3 sm:p-4">
          {error ? (
            <div className="mb-2.5 flex items-start justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[11.5px] text-rose-700">
              <span>{error}</span>
              <button
                type="button"
                onClick={() => setError("")}
                className="rounded p-0.5 text-rose-500 hover:bg-rose-100"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : null}

          <div className="mb-2 flex items-center gap-1.5 overflow-x-auto pb-0.5">
            {[
              {
                label: "Verify Top 3 Sites",
                prompt: "Verify our top 3 buyers' websites live right now and confirm which emails or WhatsApp numbers are active.",
              },
              {
                label: "30-Day GTM Idea",
                prompt: "Propose one sharp new export business development idea for Shubh Bhoomi based on this dataset and how to test it in 30 days.",
              },
              {
                label: "Check Borax HS 2840",
                prompt: "Query UN Comtrade 2024 imports for Borax (HS 2840) across Nigeria, Tanzania, and South Africa and compare with Caustic Soda.",
              },
            ].map((chip) => (
              <button
                key={chip.label}
                type="button"
                disabled={backendStatus !== "ready" || sending}
                onClick={() => void sendMessage(chip.prompt)}
                className="shrink-0 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-600 transition hover:border-teal-300 hover:bg-teal-50 hover:text-[#0F766E] disabled:opacity-50"
              >
                {chip.label}
              </button>
            ))}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              void sendMessage(input);
            }}
            className="flex items-end gap-2"
          >
            <textarea
              ref={inputRef}
              rows={2}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void sendMessage(input);
                }
              }}
              placeholder={
                backendStatus === "ready"
                  ? "Ask Bhoomi anything or verify a buyer live... (Enter to send)"
                  : "Waiting for backend API to come online..."
              }
              disabled={sending}
              className="max-h-32 min-h-[44px] flex-1 resize-none rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-800 placeholder:text-slate-400 focus:border-[#1B365D] focus:bg-white focus:outline-none disabled:opacity-60"
            />
            <button
              type="submit"
              disabled={!input.trim() || sending || backendStatus !== "ready"}
              className="inline-flex h-11 shrink-0 items-center justify-center gap-1.5 rounded-xl bg-[#1B365D] px-3.5 text-xs font-semibold text-white shadow-xs transition hover:bg-[#132846] disabled:cursor-not-allowed disabled:opacity-50 sm:px-4"
            >
              {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
              <span className="hidden sm:inline">Send</span>
            </button>
          </form>
        </div>
      </aside>
    </div>
  );
}
