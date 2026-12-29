# backend/app/main.py
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import (
    ALLOW_OPEN_RUN,
    BREVO_API_KEY,
    CORS_ORIGINS,
    EMAIL_DRY_RUN,
    ENABLE_PLAYWRIGHT,
    GEMINI_API_KEY,
    GROQ_API_KEY,
)
from app.db.session import check_db_health, init_db
from app.routers import ai, buyers, export, ml, outreach, research, runs, snapshot
from app.services.search_providers import get_configured_search_providers
from app.services.sheets import is_sheets_configured


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Shubh Bhoomi Export Market Intelligence API",
    version="2.0.0",
    description=(
        "High-throughput B2B export intelligence, Neon Postgres historical data store, "
        "async multi-provider discovery, entity deduplication, MX/GLEIF verification, and Google Sheets sync."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-Demo-Passcode", "X-Webhook-Secret"],
)

app.include_router(snapshot.router)
app.include_router(buyers.router)
app.include_router(ml.router)
app.include_router(outreach.router)
app.include_router(runs.router)
app.include_router(research.router)
app.include_router(export.router)
app.include_router(ai.router)


@app.get("/api/health", tags=["Health"])
def health_check():
    db_status = check_db_health()
    return {
        "status": "ok" if db_status["connected"] else "degraded",
        "version": "2.0.0",
        "database": db_status,
        "sheets_configured": is_sheets_configured(),
        "search_providers": get_configured_search_providers(),
        "gemini_configured": bool(GEMINI_API_KEY),
        "groq_configured": bool(GROQ_API_KEY),
        "llm_configured": bool(GEMINI_API_KEY or GROQ_API_KEY),
        "playwright_enabled": ENABLE_PLAYWRIGHT,
        "email_provider": "brevo" if BREVO_API_KEY else "dry_run_only",
        "email_dry_run": EMAIL_DRY_RUN,
        "passcode_required": not ALLOW_OPEN_RUN,
    }
