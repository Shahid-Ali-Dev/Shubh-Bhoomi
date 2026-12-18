# backend/app/main.py
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import ALLOW_OPEN_RUN, CORS_ORIGINS, GEMINI_API_KEY, GROQ_API_KEY
from app.routers import ai, export, research, snapshot
from app.services.sheets import is_sheets_configured

app = FastAPI(
    title="Shubh Bhoomi Export Market Intelligence API",
    version="1.0.0",
    description="Automated UN Comtrade market intelligence, buyer discovery, contact scraping, and Google Sheets sync.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-Demo-Passcode"],
)

app.include_router(snapshot.router)
app.include_router(research.router)
app.include_router(export.router)
app.include_router(ai.router)


@app.get("/api/health", tags=["Health"])
def health_check():
    return {
        "status": "ok",
        "sheets_configured": is_sheets_configured(),
        "gemini_configured": bool(GEMINI_API_KEY),
        "groq_configured": bool(GROQ_API_KEY),
        "llm_configured": bool(GEMINI_API_KEY or GROQ_API_KEY),
        "passcode_required": not ALLOW_OPEN_RUN,
    }