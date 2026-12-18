# Shubh Bhoomi · Export Market Intelligence Platform

An automated B2B export research pipeline and executive dashboard built for **Shubh Bhoomi** to identify high-potential overseas markets, discover and verify industrial chemical buyers, enrich direct outreach contacts, and generate AI go-to-market recommendations — all persisted in **Google Sheets**.

> **Live Links** *(update after deployment)*
> - **Dashboard (Vercel):** `https://shubh-bhoomi.vercel.app`
> - **API Docs (Render):** `https://shubh-bhoomi.onrender.com/docs`
> - **Live Google Sheet:** `https://docs.google.com/spreadsheets/d/1MXwrSgyuMpYeQDM3bBUyKkvpKJSK9EsnG9QSaKY39t0`
> - **Walkthrough Video:** `https://drive.google.com/file/d/1eGYgJJQJYZqjon9J-4kkxK1Ccjj_5UYu/view?usp=sharing`
> - **Demo Update Passcode:** *Shared separately in submission message*

---

## Why It's Built This Way

- **Zero API waste on page load:** Opening the dashboard only reads the saved Google Sheet snapshot (via Next.js direct Sheets API v4 reads on Vercel or FastAPI `/api/snapshot`). UN Comtrade, web search, contact scraping, and LLM calls run **only** when triggered from the **Configure & Update** dialog.
- **Multi-domain & configurable:** Supports preset HS domains (**Caustic Soda Flakes `281511`**, **Borax `2840`**, **Gum Arabic / Powder `130120`**) or any custom 4–6 digit HS code, choosing between Shubh Bhoomi's Africa focus markets or UN Comtrade global top-N importers.
- **Resilient scraping & extraction:** Combines multi-batch `ddgs` search, URL/classifieds sanitization, structured **Gemini → Groq failover** extraction (with TTL cooldown), parallel live HTML contact scraping (`mailto:`, `tel:`, `wa.me/`, Cloudflare-encoded emails), and automated HQ/fit auditing.
- **CRM-ready Google Sheets + Excel export:** Writes and styles 5 tabs (`1_Target_Markets`, `2_Verified_Buyers`, `3_Sources_Methodology`, `4_AI_Insights`, `5_Run_History`) with frozen headers, currency formulas, conditional status colors, and clickable `=HYPERLINK()` links, plus a one-click `.xlsx` stream export.

---

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend (Vercel)** | Next.js (App Router, TypeScript), Tailwind CSS v4, Recharts, Lucide Icons |
| **Backend (Render)** | FastAPI, Uvicorn, Pydantic v2, Python 3.13, `google-genai`, `ddgs`, `pandas`, `openpyxl`, `gspread` |
| **Trade Data** | UN Comtrade Public API v1 (with caching & 429 retry/backoff) |
| **Persistence** | Google Sheets API v4 (read/write, survives ephemeral free-tier disk resets) |

---

## How the Pipeline Runs

1. **Read path (instant):** Browser loads `/api/snapshot` → reads saved Google Sheets tabs via `values.batchGet` (`FORMULA` mode parses `=HYPERLINK()` cells back into clickable JSON links).
2. **Update path (on demand):** **Configure & Update** dialog sends `POST /api/jobs/run` with `X-Demo-Passcode` → FastAPI executes the job via `BackgroundTasks` while the UI polls `GET /api/jobs/{job_id}` for live progress and logs.
3. **Sync path:** Pipeline pulls UN Comtrade stats → searches & extracts buyer candidates → scrapes & audits websites concurrently → generates grounded AI strategy recommendations → formats and writes all 5 tabs to Google Sheets + updates Run History.

---

## Project Structure

```text
Shubh-Bhoomi/
├── backend/
│   ├── app/
│   │   ├── main.py                # FastAPI entrypoint, CORS, /api/health
│   │   ├── config.py              # HS presets, country metadata, env vars, domain filters
│   │   ├── schemas.py             # Pydantic models (API + LLM structured outputs)
│   │   ├── utils.py               # URL sanitizer, phone/email formatting, caches
│   │   ├── routers/
│   │   │   ├── snapshot.py        # GET /api/presets, GET /api/snapshot
│   │   │   ├── research.py        # POST /api/jobs/run, GET /api/jobs/{job_id}
│   │   │   └── export.py          # GET /api/export/xlsx
│   │   └── services/
│   │       ├── comtrade.py        # UN Comtrade API client + top-N ranking
│   │       ├── search.py          # Multi-batch DDGS + classifieds blocklist
│   │       ├── llm.py             # Gemini <-> Groq failover + AI insights
│   │       ├── scraper.py         # Live HTML contact scraper + buyer fit audit
│   │       ├── sheets.py          # gspread batch reader/writer + corporate styling
│   │       ├── excel.py           # openpyxl workbook builder (disk + memory stream)
│   │       └── jobs.py            # Background task runner + single-job lock
│   ├── requirements.txt
│   ├── render.yaml
│   └── .env.example
├── frontend/
│   ├── app/
│   │   ├── api/snapshot/route.ts  # Direct Sheets read (Vercel) / backend proxy fallback
│   │   ├── icon.png               # Browser favicon (Next.js App Router convention)
│   │   ├── globals.css
│   │   ├── layout.tsx
│   │   └── page.tsx
│   ├── components/                # TopBar, KpiStrip, ChartsGrid, AiInsightsPanel, BuyersTable, UpdateConfigDialog
│   ├── lib/                       # api.ts, sheets-direct.ts, types.ts
│   ├── public/shubh-bhoomi-logo.png
│   └── .env.example
├── .gitignore
└── README.md
```

---

## Local Setup

### 1. Backend (`backend/`)
```bash
cd backend
pip install -r requirements.txt
cp .env.example .env
# Fill in GEMINI_API_KEY (and/or GROQ_API_KEY), GOOGLE_SHEET_ID, DEMO_RUN_PASSCODE,
# and place service_account.json inside backend/ (gitignored).
python -m uvicorn app.main:app --reload --port 8000
```
Open API docs at `http://127.0.0.1:8000/docs`.

### 2. Frontend (`frontend/`)
```bash
cd frontend
npm install
cp .env.example .env.local
# Set NEXT_PUBLIC_API_BASE_URL=[http://127.0.0.1:8000](http://127.0.0.1:8000)
npm run dev
```
Open the dashboard at `http://localhost:3000`.

---

## Deployment (Render + Vercel)

- **Render (Backend Web Service):** Set Root Directory to `backend`, Build Command `pip install -r requirements.txt`, Start Command `uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Add `GEMINI_API_KEY`, `GROQ_API_KEY`, `GOOGLE_SHEET_ID`, `GOOGLE_SERVICE_ACCOUNT_JSON` (full single-line JSON), `DEMO_RUN_PASSCODE`, and `CORS_ORIGINS` (your Vercel URL).
- **Vercel (Frontend):** Set Root Directory to `frontend`. Add `NEXT_PUBLIC_API_BASE_URL` (your Render URL), plus `GOOGLE_SHEET_ID` and `GOOGLE_SERVICE_ACCOUNT_JSON` so initial page loads read Google Sheets directly without waiting for Render's free tier to wake up.

---

## Data Notes

- Macro import values and supplier shares come from **UN Comtrade Public API v1** (2024 annual imports for HS `281511`).
- Company websites, emails, phones, and WhatsApp links are extracted from publicly accessible corporate sites and should be confirmed during pre-outreach checks (e.g., COA/SDS and MOQ terms).