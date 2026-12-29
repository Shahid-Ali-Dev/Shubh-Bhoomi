# Shubh Bhoomi v2.5 · AI Export Market Intelligence & Outreach Platform

An end-to-end **B2B export intelligence, machine learning lead scoring, trade demand forecasting, buyer hygiene, and humanized multi-channel outreach platform** built with **FastAPI, Next.js 16 (App Router), Neon PostgreSQL, scikit-learn / statsmodels, Gemini / Groq, and Brevo**.

> **Live Deployment**
> - **Dashboard (Vercel):** `https://shubh-bhoomi.vercel.app`
> - **API Docs (Render):** `https://shubh-bhoomi.onrender.com/docs`
> - **Google Sheet Sync:** `https://docs.google.com/spreadsheets/d/1MXwrSgyuMpYeQDM3bBUyKkvpKJSK9EsnG9QSaKY39t0`

---

## Demo Video

> **TODO: Add walkthrough video link here**
>
> Replace the placeholder block below with your YouTube / Loom / MP4 walkthrough link once recorded:
>
> ```markdown
> [![Shubh Bhoomi v2.5 Demo Video](docs/demo-thumbnail.png)](https://YOUR-DEMO-VIDEO-URL)
> ```
>
> **Suggested 2–3 min demo flow:** Overview & multi-select CRM → `Ctrl/Cmd+K` quick copy → Leads Explorer noise cleanup & AI Site Research → ML Studio Labeling Deck & What-If Simulator → Forecasts 80% CI fan chart & AI Trade Brief → Outreach Draft Studio AI rewrites & WhatsApp opener → Split-pane Inbox reply triage.

---

## Platform Workspaces (v2.5)

| Route | Workspace | What You Can Do |
| :--- | :--- | :--- |
| `/` | **Executive Overview** | Google Sheets-synced KPI strip, UN Comtrade market cards, interactive charts, AI Strategy Insights, **multi-select Buyer Data table** (bulk copy emails/contact cards, bulk CRM stage tagging, selected CSV/JSON export), Configure & Update pipeline runner, and **Bhoomi AI Copilot** with live tool verification. |
| `/leads` | **Leads Explorer (CRM)** | Server-side paginated DB explorer (1,000–100,000+ rows), clickable KPI cards, saved quick-filter chips (*Outreach-Ready*, *Named Contacts*, *Has WhatsApp*, *WA Only*, *Needs Review*, *Foreign HQ*, *Duplicates*, *Noise Suspect*, *Unlabeled ML*, *Bonus Overlap*), desktop table / mobile card views, 1-click copy shortcuts (`email`, `phone`, full card), `/` search hotkey, bulk qualify/disqualify/copy emails, tabbed Buyer Dossier with inline edit & **AI Site Research**, **Noise Cleanup Preview** modal, **Duplicate Group Auditor**, and **WhatsApp opener** generator. |
| `/markets` | **Forecasts & Trade Intelligence** | HS code pill switcher (`281511`, `2840`, `130120`), `+1Y/+2Y/+3Y` horizon toggle, **Demand Forecast Fan Chart with shaded 80% CI band**, **India Supply Share Trajectory**, **Opportunity Matrix scatter plot** (`3Y CAGR` vs `India Share`, sized by import USD), expandable **Rolling-Origin Backtest Drawer** (Naive vs Ridge vs Damped Holt), `View Buyers →` deep links, and **AI Market Entry Brief**. |
| `/ml` | **ML Studio & Segmentation** | 4-tab studio: **Model Metrics & Features** (CV bar chart + comparison table + feature importances + honest weak-supervision disclaimer), **Score Funnel & Tiers** (probability histogram + Tier A/B/C/D links), **Active Learning Labeling Deck** (review uncertain leads fast with `Q` / `D` / `S` hotkeys toward the 40-label pure human threshold), and **Clusters & What-If Lead Score Simulator**. |
| `/outreach` | **Outreach Studio & 5-Step Sequencer** | Pipeline progress bars per campaign, safe **`DRY_RUN`** mode, extended **Sender Credibility Profile** (name, title, WhatsApp, website, MOQ, sample policy, lead time, payment terms, physical address), **Draft Studio** (independently scrolling buyer rail + prev/next arrows + Touch 1–5 filter pills), **0–100 Human/Anti-Spam Score**, personalization hit tags, **AI Rewrite Toolbar** (*Regenerate*, *Shorter*, *Casual*, *Subject Ideas*, *COA / Specs Angle*, *Sample Angle*), 1-click copy draft, and **WhatsApp opener** launcher. |
| `/inbox` | **Inbox, Timeline & Suppression** | 3-tab audit client: **Split-Pane Conversations** (live status pill counts, search, campaign/country/warnings/sort filters, pause/resume, collapsed auto-cancelled touches, **AI Reply Classifier & Draft Response**), **Global Activity Timeline** (filterable event audit log + CSV export), and **Suppression Manager** (search, type filter, add single, **bulk paste import**, remove confirm, CSV export). |

---

## Core Engineering & AI Capabilities

| Layer | Capabilities |
| :--- | :--- |
| **App Shell & Mobile UX** | Desktop top nav with live draft/reply/unlabeled badge counters, **`Ctrl/Cmd+K` Command Palette** (jump pages + search DB leads + copy email instantly), **mobile frosted bottom navigation bar** (`Overview`, `Leads`, `Outreach`, `Inbox`, `More` bottom sheet), global **Bhoomi AI Copilot** on every page, global toast notifications, reference-counted body scroll lock across all modals/drawers, in-memory TTL GET cache (`20s`) with mutation invalidation, and structured loading skeletons with zero false-empty flashes. |
| **High-Throughput Async Scraping** | Scales up to **1,000 buyers/run** using pooled HTTP/2 `httpx.AsyncClient`, per-domain rate limits, `robots.txt` cache, parallel `/contact` fan-out, and optional **Playwright** fallback (`ENABLE_PLAYWRIGHT=true`) for JS/403 sites. |
| **Multi-Provider Search Failover** | Automatic failover router: **Serper.dev → Brave Search API → DDGS** with per-provider cooldowns + sector × city × local-language query expansion. |
| **Entity Resolution & Data Hygiene** | 3-stage country-blocked deduplication (canonical domain → shared email/phone → RapidFuzz fuzzy name), cached **DNS MX verification**, disposable/placeholder email blocking, optional **GLEIF LEI** verification, SEO/HTML-entity company name cleaning, repeated pipe-note deduplication, foreign-phone HQ mismatch flags, and fuzzy email-typo detection (e.g. misspelled domains vs website host). |
| **Humanized Personalization Engine** | [personalization.py](backend/app/services/outreach/personalization.py) extracts real contact first names (`jeffreyp@` → `Jeffrey`) & role hints (`md@`, `procurement@`, `tradedesk@`), product-form cues from verified source URLs (`flakes`, `pearls`, `lye`, `edible oil`, `water treatment`), live buyer site snippets, and full Sender Profile credibility details — eliminating robotic clichés and spam triggers. |
| **ML & Time-Series Forecasting** | Documented in [MODEL_CARD.md](backend/ml/MODEL_CARD.md): **Lead Qualification Scorer** (Stratified CV: LogisticRegression / RandomForest / GradientBoosting + per-lead explanations + active learning), **UN Comtrade Demand Forecaster** (rolling-origin backtest: Naive vs Ridge vs Damped Holt + 80% CI), and **Buyer Sector Clustering** (`TF-IDF + KMeans`). |
| **Compliant 5-Step Sequencer** | Grounded Gemini/Groq generation with industry-specific human fallback templates, **Brevo API** + safe `DRY_RUN=true` sandbox, **2–3 business day gaps** (skipping Sat/Sun globally & Fri/Sat for MENA), auto-stop on reply / 5 emails / bounce / unsubscribe, global suppression list, and RFC 8058 one-click unsubscribe. |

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
Open Swagger docs at `http://127.0.0.1:8000/docs`. Additive `sender_profiles` columns auto-migrate safely on startup for both SQLite and PostgreSQL.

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

## Key API Endpoints

| Group | Endpoints |
| :--- | :--- |
| **Buyers & Hygiene** | `GET /api/buyers` (filters, `quick_filter`, sort, pagination) · `GET /api/buyers/stats` (incl. health counts) · `GET /api/buyers/duplicates` · `PATCH /api/buyers/{id}` · `POST /api/buyers/{id}/enrich` · `POST /api/buyers/{id}/label` · `POST /api/buyers/bulk-label` · `POST /api/buyers/cleanup?apply=false\|true` |
| **Markets & ML** | `GET /api/markets/timeseries` · `GET /api/markets/forecast` · `POST /api/markets/backfill` · `POST /api/ai/market-brief` · `GET /api/ml/status` · `GET /api/ml/distribution` · `POST /api/ml/simulate` · `POST /api/ml/train` · `GET /api/ml/clusters` |
| **Outreach & Inbox** | `GET /api/outreach/summary` · `GET/PUT /api/outreach/sender` · `GET/POST /api/outreach/campaigns` · `POST /api/outreach/campaigns/{id}/enroll\|approve\|pause\|resume` · `POST /api/outreach/messages/{id}/regenerate` · `POST /api/outreach/buyers/{id}/whatsapp-draft` · `GET /api/outreach/inbox` · `POST /api/outreach/sequences/{id}/classify-reply\|pause\|resume` · `GET /api/outreach/events` · `GET/POST/DELETE /api/outreach/suppression` · `POST /api/outreach/suppression/bulk` |
| **AI Copilot & Export** | `POST /api/chat` · `POST /api/insights/refresh` · `GET /api/export/csv` · `GET /api/export/excel` · `GET /api/snapshot` |

---

## Keyboard Shortcuts

| Context | Shortcut | Action |
| :--- | :--- | :--- |
| Global | `Ctrl+K` / `Cmd+K` | Open Command Palette (jump pages & search/copy lead emails) |
| Leads Explorer (`/leads`) | `/` | Focus search bar |
| ML Labeling Deck (`/ml`) | `Q` / `D` / `S` | Qualify / Disqualify / Skip uncertain lead card |
| Drawers & Modals | `Esc` | Close active palette or overlay |

---

## Testing & CI

```powershell
# Backend
python -m ruff check backend/app backend/tests --select E,F --ignore E501
python -m pytest backend/tests -v

# Frontend
cd frontend
npx tsc --noEmit
npm run lint
npm run build
```

GitHub Actions ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs `ruff`, `pytest` (21 tests), `tsc --noEmit`, and `npm run build` on every push and PR.

---

## Docs & Guides

- [ML Model Card](backend/ml/MODEL_CARD.md) — features, CV metrics, honest weak-supervision vs human active-learning policy
- [Deliverability & Compliance Guide](backend/docs/deliverability-and-compliance.md) — SPF/DKIM/DMARC warmup, stop conditions, Brevo webhooks, RFC 8058 unsubscribe
- [Backend `.env.example`](backend/.env.example) — Neon, Serper, Brave, Brevo, Playwright, Sheets, security settings
