// frontend/components/shell/CopyButton.tsx
"use client";

import { useState } from "react";
import { Check, Copy } from "lucide-react";
import { useToast } from "./ToastProvider";

interface CopyButtonProps {
  value: string;
  label?: string;
  toastMessage?: string;
  title?: string;
  className?: string;
  iconOnly?: boolean;
  size?: "xs" | "sm";
}

export default function CopyButton({
  value,
  label,
  toastMessage,
  title,
  className = "",
  iconOnly = false,
  size = "xs",
}: CopyButtonProps) {
  const [copied, setCopied] = useState(false);
  const { notify } = useToast();

  const handleCopy = async (e: React.MouseEvent) => {
    e.stopPropagation();
    e.preventDefault();
    if (!value) return;
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      notify(toastMessage || `Copied: ${value.length > 48 ? value.slice(0, 48) + "…" : value}`, "success");
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      notify("Clipboard access blocked — please copy manually.", "warning");
    }
  };

  const iconCls = size === "sm" ? "h-3.5 w-3.5" : "h-3 w-3";

  return (
    <button
      type="button"
      onClick={(e) => void handleCopy(e)}
      title={title || `Copy ${label || value}`}
      aria-label={title || `Copy ${label || value}`}
      className={`inline-flex shrink-0 items-center justify-center gap-1 rounded-md border transition active:scale-95 ${
        copied
          ? "border-emerald-300 bg-emerald-50 text-emerald-700"
          : "border-slate-200 bg-white text-slate-500 hover:border-slate-300 hover:bg-slate-50 hover:text-slate-800"
      } ${iconOnly ? "p-1" : "px-2 py-1 text-[11px] font-medium"} ${className}`}
    >
      {copied ? <Check className={iconCls} /> : <Copy className={iconCls} />}
      {!iconOnly && label ? <span>{copied ? "Copied" : label}</span> : null}
    </button>
  );
}
