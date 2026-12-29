// frontend/components/shell/ToastProvider.tsx
"use client";

import { createContext, useCallback, useContext, useState } from "react";
import { AlertCircle, AlertTriangle, CheckCircle2, Info, X } from "lucide-react";

type ToastKind = "success" | "error" | "info" | "warning";

interface ToastItem {
  id: number;
  kind: ToastKind;
  message: string;
}

interface ToastContextValue {
  notify: (message: string, kind?: ToastKind) => void;
}

const ToastContext = createContext<ToastContextValue>({
  notify: () => {},
});

export function useToast() {
  return useContext(ToastContext);
}

let seq = 1;

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const notify = useCallback((message: string, kind: ToastKind = "success") => {
    const id = seq++;
    setToasts((prev) => [...prev.slice(-3), { id, kind, message }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, kind === "error" ? 5000 : 3400);
  }, []);

  return (
    <ToastContext.Provider value={{ notify }}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed right-3 bottom-20 left-3 z-[80] flex flex-col items-center gap-2 md:right-5 md:bottom-5 md:left-auto md:items-end"
      >
        {toasts.map((t) => {
          const Icon =
            t.kind === "error"
              ? AlertCircle
              : t.kind === "warning"
                ? AlertTriangle
                : t.kind === "info"
                  ? Info
                  : CheckCircle2;
          const styles =
            t.kind === "error"
              ? "border-rose-700 bg-rose-950 text-rose-50"
              : t.kind === "warning"
                ? "border-amber-700 bg-amber-950 text-amber-50"
                : t.kind === "info"
                  ? "border-slate-700 bg-slate-900 text-white"
                  : "border-emerald-700 bg-slate-900 text-white";
          const iconColor =
            t.kind === "error"
              ? "text-rose-400"
              : t.kind === "warning"
                ? "text-amber-400"
                : t.kind === "info"
                  ? "text-sky-400"
                  : "text-emerald-400";

          return (
            <div
              key={t.id}
              role="status"
              className={`pointer-events-auto flex max-w-md items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs font-medium shadow-xl transition ${styles}`}
            >
              <Icon className={`h-4 w-4 shrink-0 ${iconColor}`} />
              <span className="leading-snug">{t.message}</span>
              <button
                type="button"
                onClick={() => dismiss(t.id)}
                aria-label="Dismiss notification"
                className="ml-1 rounded p-0.5 opacity-60 hover:bg-white/10 hover:opacity-100"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}
