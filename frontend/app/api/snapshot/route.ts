// frontend/app/api/snapshot/route.ts
import { NextResponse } from "next/server";
import {
  isDirectSheetsConfigured,
  readSnapshotDirectFromSheets,
} from "@/lib/sheets-direct";

const BACKEND_BASE_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

export async function GET(req: Request) {
  const { searchParams } = new URL(req.url);
  const fresh = searchParams.get("fresh") === "1";

  // Preferred path on Vercel: direct read from Google Sheets API v4 (zero Render cold-start wait)
  if (isDirectSheetsConfigured()) {
    try {
      const snapshot = await readSnapshotDirectFromSheets();
      return NextResponse.json(snapshot, {
        headers: { "Cache-Control": "no-store" },
      });
    } catch (directErr) {
      // Fall through to backend proxy only if direct read errors
      console.error("Direct Sheets snapshot read failed:", directErr);
    }
  }

  // Fallback path (ideal for local dev using FastAPI directly)
  try {
    const upstream = await fetch(
      `${BACKEND_BASE_URL}/api/snapshot${fresh ? "?fresh=true" : ""}`,
      { cache: "no-store" }
    );
    const body = await upstream.json();
    return NextResponse.json(body, {
      status: upstream.status,
      headers: { "Cache-Control": "no-store" },
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Backend unreachable";
    return NextResponse.json(
      { detail: `Could not reach backend snapshot endpoint: ${message}` },
      { status: 502 }
    );
  }
}