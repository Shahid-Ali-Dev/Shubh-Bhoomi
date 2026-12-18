// frontend/components/AiMascot.tsx
"use client";

interface AiMascotProps {
  size?: "xs" | "sm" | "md" | "lg";
  mood?: "idle" | "online" | "thinking" | "offline";
  className?: string;
}

const SIZE_MAP = {
  xs: 20,
  sm: 26,
  md: 34,
  lg: 52,
};

export default function AiMascot({
  size = "sm",
  mood = "online",
  className = "",
}: AiMascotProps) {
  const px = SIZE_MAP[size];
  const isThinking = mood === "thinking";
  const isOffline = mood === "offline";

  const visorGlow = isOffline
    ? "#94A3B8"
    : isThinking
      ? "#FBBF24"
      : "#2DD4BF";

  const antennaColor = isOffline
    ? "#CBD5E1"
    : isThinking
      ? "#F59E0B"
      : "#14B8A6";

  return (
    <svg
      width={px}
      height={px}
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      className={`shrink-0 ${className}`}
    >
      <defs>
        <linearGradient id="sb-mascot-shell" x1="10" y1="12" x2="54" y2="58" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#1B365D" />
          <stop offset="100%" stopColor="#0F766E" />
        </linearGradient>
        <linearGradient id="sb-mascot-visor" x1="16" y1="24" x2="48" y2="42" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#0F172A" />
          <stop offset="100%" stopColor="#1E293B" />
        </linearGradient>
      </defs>

      {/* Antenna mast & glowing trade-compass beacon */}
      <line
        x1="32"
        y1="8"
        x2="32"
        y2="16"
        stroke="#94A3B8"
        strokeWidth="3"
        strokeLinecap="round"
      />
      <circle
        cx="32"
        cy="7"
        r="4.2"
        fill={antennaColor}
        className={isThinking ? "animate-ping" : ""}
        style={{ transformOrigin: "32px 7px", opacity: isThinking ? 0.55 : 0 }}
      />
      <circle cx="32" cy="7" r="3.6" fill={antennaColor} stroke="#FFFFFF" strokeWidth="1.2" />

      {/* Side ear-pods */}
      <rect x="6" y="27" width="6" height="14" rx="3" fill="#0F766E" />
      <rect x="52" y="27" width="6" height="14" rx="3" fill="#0F766E" />

      {/* Main rounded shield/head */}
      <rect
        x="10"
        y="15"
        width="44"
        height="39"
        rx="14"
        fill="url(#sb-mascot-shell)"
        stroke="#E2E8F0"
        strokeWidth="1.5"
      />

      {/* Subtle forehead trade-globe arc */}
      <path
        d="M23 19.5C26 18 38 18 41 19.5"
        stroke="#5EEAD4"
        strokeOpacity="0.45"
        strokeWidth="1.5"
        strokeLinecap="round"
      />

      {/* Dark visor */}
      <rect
        x="16"
        y="23"
        width="32"
        height="19"
        rx="8"
        fill="url(#sb-mascot-visor)"
        stroke="#334155"
        strokeWidth="1"
      />

      {/* Expressive eyes */}
      {isThinking ? (
        <>
          <circle cx="24.5" cy="32.5" r="3.2" fill={visorGlow} className="animate-pulse" />
          <circle cx="32" cy="32.5" r="2.2" fill="#5EEAD4" className="animate-pulse" />
          <circle cx="39.5" cy="32.5" r="3.2" fill={visorGlow} className="animate-pulse" />
        </>
      ) : isOffline ? (
        <>
          <line x1="21.5" y1="32.5" x2="27.5" y2="32.5" stroke={visorGlow} strokeWidth="2.4" strokeLinecap="round" />
          <line x1="36.5" y1="32.5" x2="42.5" y2="32.5" stroke={visorGlow} strokeWidth="2.4" strokeLinecap="round" />
        </>
      ) : (
        <>
          <rect x="21.5" y="28.5" width="5.5" height="7" rx="2.75" fill={visorGlow} />
          <rect x="37" y="28.5" width="5.5" height="7" rx="2.75" fill={visorGlow} />
          {/* Friendly glint */}
          <circle cx="23.3" cy="30.5" r="1.1" fill="#FFFFFF" />
          <circle cx="38.8" cy="30.5" r="1.1" fill="#FFFFFF" />
        </>
      )}

      {/* Friendly smile / status bar */}
      <path
        d={isOffline ? "M26 47.5H38" : "M25.5 46.5C28 49 36 49 38.5 46.5"}
        stroke={isOffline ? "#94A3B8" : "#5EEAD4"}
        strokeWidth="2.2"
        strokeLinecap="round"
      />

      {/* Base collar */}
      <path
        d="M22 54.5C22 54.5 26 57.5 32 57.5C38 57.5 42 54.5 42 54.5"
        stroke="#0F766E"
        strokeWidth="3"
        strokeLinecap="round"
      />
    </svg>
  );
}
