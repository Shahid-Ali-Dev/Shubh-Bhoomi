// frontend/app/layout.tsx
import type { Metadata } from "next";
import { Inter } from "next/font/google";
import AppShell from "@/components/shell/AppShell";
import "./globals.css";

const inter = Inter({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-inter",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Shubh Bhoomi · Export Market Intelligence v2",
  description:
    "High-throughput B2B export intelligence with Neon PostgreSQL, async scraping, ML lead scoring, UN Comtrade forecasting, and automated Brevo outreach sequences.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={inter.variable}>
      <body className="min-h-screen bg-slate-50 font-sans text-slate-900">
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
