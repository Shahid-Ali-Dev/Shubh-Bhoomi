# Shubh Bhoomi v2.0 · AI Export Market Intelligence & Outreach Platform

An end-to-end **B2B export intelligence, machine learning lead scoring, trade demand forecasting, and automated outreach sequencer** built with **FastAPI, Next.js (App Router), Neon PostgreSQL, scikit-learn/statsmodels, Gemini/Groq, and Brevo**.

> **Live Deployment**
> - **Dashboard (Vercel):** `https://shubh-bhoomi.vercel.app`
> - **API Docs (Render):** `https://shubh-bhoomi.onrender.com/docs`
> - **Google Sheet Sync:** `https://docs.google.com/spreadsheets/d/1MXwrSgyuMpYeQDM3bBUyKkvpKJSK9EsnG9QSaKY39t0`

---

## Key Capabilities (v2.0)

| Layer | What It Does |
| :--- | :--- |
| **High-Throughput Async Scraping** | Scales up to **1,000 buyers/run** using pooled HTTP/2 `httpx.AsyncClient`, per-domain rate limits, `robots.txt` cache, parallel `/contact` fan-out, and optional **Playwright** fallback (`ENABLE_PLAYWRIGHT=true`) for JS/403 sites. |
| **Multi-Provider Search Failover** | Automatic failover router: **Serper.dev → Brave Search API → DDGS** with per-provider cooldowns + sector × city × local-language query expansion. |
| **Entity Resolution & Verification** | 3-stage country-blocked deduplication (canonical domain → shared email/phone → RapidFuzz fuzzy name), cached **DNS MX verification**, disposable-domain filtering, and optional **GLEIF LEI** corporate verification. |
| **Neon PostgreSQL + History** | Normalized SQLAlchemy 2.0 schema (`buyers`, `buyer_contacts`, `buyer_snapshots`, `market_timeseries`, `research_runs`, `job_logs`, outreach & suppression tables) with automatic local SQLite fallback, run-over-run diffing, and chunked Google Sheets sync. |
| **ML & Time-Series Forecasting** | 3 real trained modules documented in [MODEL_CARD.md](backend/ml/MODEL_CARD.md): **Lead Qualification Scorer** (Stratified CV: LogisticRegression / RandomForest / GradientBoosting + per-lead explanations + active learning), **UN Comtrade Demand Forecaster** (rolling-origin backtest: Naive vs Ridge vs Damped Holt + 80% CI), and **Buyer Sector Clustering** (`TF-IDF + KMeans`). |
| **AI 5-Step Outreach Sequencer** | Grounded Gemini/Groq draft generation (with deterministic template fallback & spam/placeholder linter), **Brevo API** + safe **`DRY_RUN=true`** sandbox, **2–3 business day gaps** (skipping Sat/Sun globally & Fri/Sat for MENA), **auto-stop on reply / 5 emails / bounce / unsubscribe**, global suppression list, and RFC 8058 one-click unsubscribe. |
| **Multi-Page Next.js Dashboard** | `/` Executive Overview · `/leads` Paginated 1,000+ Leads Explorer + ML labeling · `/markets` Multi-Year Forecasts · `/ml` ML Studio & Clusters · `/outreach` Campaigns & Sequencer · `/inbox` Reply History & Suppression. |

---

## Verified Local Scraper Benchmark

Measured with [benchmark_pipeline.py](backend/scripts/benchmark_pipeline.py) against a local mock HTTP server (`200 ms` simulated latency/page, home + `/contact`):

| Buyers | Sequential (legacy style) | Async v2 (`httpx` pooled + parallel fan-out) | Speedup |
| ---: | ---: | ---: | ---: |
| 10 | 4.25s (141.0/min) | **1.14s (527.7/min)** | **3.7×** |
| 30 | 12.70s (141.8/min) | **1.56s (1,151.7/min)** | **8.1×** |
| 60 | 24.98s (144.1/min) | **1.93s (1,867.5/min)** | **13.0×** |

---

## Quickstart (Local)

### 1. Backend (`backend/`)
```powershell
cd backend
pip install -r requirements.txt
cp .env.example .env
# Fill in DATABASE_URL (Neon Postgres; leave blank for SQLite fallback),
# GEMINI_API_KEY/GROQ_API_KEY, SERPER_API_KEY, BRAVE_SEARCH_API_KEY, BREVO_API_KEY, DEMO_RUN_PASSCODE
python scripts/migrate_to_db.py --from-sheets   # Optional: import existing caches / Sheets
python -m uvicorn app.main:app --reload --port 8000
```
Open Swagger docs at `http://127.0.0.1:8000/docs`.

### 2. Frontend (`frontend/`)
```powershell
cd frontend
npm install
cp .env.example .env.local
# Ensure NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000
npm run dev
```
Open `http://localhost:3000`.

### 3. Docker Compose (Optional One-Command Stack)
```bash
docker compose up --build
```

---

## Testing & CI

```powershell
python -m ruff check backend/app backend/tests --select E,F --ignore E501
python -m pytest backend/tests -v
```

GitHub Actions ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs `ruff`, `pytest` (17 tests covering Milestones 1–3), `tsc --noEmit`, and `npm run build` on every push and PR.

---

## Docs & Guides

- [ML Model Card](backend/ml/MODEL_CARD.md) — features, CV metrics, honest weak-supervision vs human active-learning policy
- [Deliverability & Compliance Guide](backend/docs/deliverability-and-compliance.md) — SPF/DKIM/DMARC warmup, stop conditions, Brevo webhooks, RFC 8058 unsubscribe
- [Backend `.env.example`](backend/.env.example) — Neon, Serper, Brave, Brevo, Playwright, Sheets, security settings
