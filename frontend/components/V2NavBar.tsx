// frontend/components/V2NavBar.tsx
"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  BrainCircuit,
  Inbox,
  LayoutDashboard,
  Mail,
  TrendingUp,
  Users,
} from "lucide-react";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/leads", label: "Leads Explorer", icon: Users },
  { href: "/markets", label: "Forecasts", icon: TrendingUp },
  { href: "/ml", label: "ML Studio", icon: BrainCircuit },
  { href: "/outreach", label: "Outreach", icon: Mail },
  { href: "/inbox", label: "Inbox & History", icon: Inbox },
];

export default function V2NavBar() {
  const pathname = usePathname();
  return (
    <nav
      aria-label="Platform sections"
      className="border-b border-slate-200 bg-slate-900 text-slate-300"
    >
      <div className="mx-auto flex max-w-7xl items-center gap-1 overflow-x-auto px-3.5 py-1.5 sm:px-6 lg:px-8">
        <span className="mr-2 hidden rounded bg-teal-500/20 px-1.5 py-0.5 text-[10px] font-bold tracking-wider text-teal-300 uppercase sm:inline">
          v2.0
        </span>
        {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
          const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
          return (
            <Link
              key={href}
              href={href}
              className={`inline-flex shrink-0 items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium transition whitespace-nowrap ${
                active
                  ? "bg-white/15 text-white"
                  : "text-slate-300 hover:bg-white/10 hover:text-white"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
