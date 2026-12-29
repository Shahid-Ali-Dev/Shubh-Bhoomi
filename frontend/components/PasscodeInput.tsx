// frontend/components/PasscodeInput.tsx
"use client";

import { useState } from "react";
import { Eye, EyeOff, Lock } from "lucide-react";
import { setStoredPasscode } from "@/lib/api";

interface PasscodeInputProps {
  value: string;
  onChange: (val: string) => void;
  placeholder?: string;
  className?: string;
}

export default function PasscodeInput({
  value,
  onChange,
  placeholder = "Demo passcode",
  className = "",
}: PasscodeInputProps) {
  const [visible, setVisible] = useState(false);

  return (
    <div className={`relative w-full sm:w-44 ${className}`}>
      <Lock className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
      <input
        type={visible ? "text" : "password"}
        value={value}
        autoComplete="off"
        onChange={(e) => {
          onChange(e.target.value);
          setStoredPasscode(e.target.value);
        }}
        placeholder={placeholder}
        className="w-full rounded-lg border border-slate-200 bg-white py-2 pr-8 pl-8 text-xs text-slate-800 shadow-2xs transition focus:border-[#1B365D] focus:ring-1 focus:ring-[#1B365D]/20 focus:outline-none"
      />
      <button
        type="button"
        onClick={() => setVisible((v) => !v)}
        aria-label={visible ? "Hide passcode" : "Show passcode"}
        title={visible ? "Hide passcode" : "Show passcode"}
        className="absolute top-1/2 right-1.5 -translate-y-1/2 rounded p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
      >
        {visible ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
      </button>
    </div>
  );
}
