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
      console.error("Direct Sheets snapshot read failed:", directErr);
    }
  }

  const upstreamUrl = `${BACKEND_BASE_URL}/api/snapshot${fresh ? "?fresh=true" : ""}`;
  try {
    const upstream = await fetch(upstreamUrl, { cache: "no-store" });
    const rawText = await upstream.text();
    let body: unknown;
    try {
      body = JSON.parse(rawText);
    } catch {
      body = { detail: rawText || `Upstream returned HTTP ${upstream.status}` };
    }
    if (upstream.status === 404) {
      return NextResponse.json(
        {
          detail: `Upstream ${upstreamUrl} returned 404 Not Found. Check that the Shubh Bhoomi v2 backend (not an older process) is running on ${BACKEND_BASE_URL}.`,
        },
        { status: 502, headers: { "Cache-Control": "no-store" } }
      );
    }
    return NextResponse.json(body, {
      status: upstream.status,
      headers: { "Cache-Control": "no-store" },
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Backend unreachable";
    return NextResponse.json(
      { detail: `Could not reach backend at ${upstreamUrl}: ${message}` },
      { status: 502 }
    );
  }
}
