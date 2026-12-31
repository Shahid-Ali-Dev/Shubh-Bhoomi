# backend/app/db/session.py
import logging
from typing import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import DATABASE_URL, IS_POSTGRES

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


def _build_engine():
    if IS_POSTGRES:
        # Tuned for Neon serverless PostgreSQL (auto-suspend friendly, SSL pooler safe)
        return create_engine(
            DATABASE_URL,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
            pool_recycle=300,
            connect_args={"connect_timeout": 10},
            future=True,
        )

    # Local SQLite fallback (zero-config dev & unit tests)
    eng = create_engine(
        DATABASE_URL,
        connect_args={"check_same_thread": False, "timeout": 30},
        future=True,
    )

    @event.listens_for(eng, "connect")
    def _set_sqlite_pragma(dbapi_conn, _connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA busy_timeout=10000;")
        cursor.close()

    return eng


engine = _build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _ensure_sender_profile_columns() -> None:
    """Idempotently adds v2.5 SenderProfile columns on existing SQLite/Postgres databases."""
    new_cols = [
        ("sender_title", "VARCHAR(120) DEFAULT 'Export Manager'"),
        ("phone_whatsapp", "VARCHAR(80) DEFAULT ''"),
        ("website_url", "VARCHAR(260) DEFAULT ''"),
        ("linkedin_url", "VARCHAR(260) DEFAULT ''"),
        ("company_oneliner", "VARCHAR(300) DEFAULT 'Direct Indian exporter of industrial chemicals & gum powders'"),
        ("moq", "VARCHAR(120) DEFAULT '1 x 20-ft FCL (24-25 MT)'"),
        ("sample_policy", "VARCHAR(200) DEFAULT 'Batch COA & lab sample available before order'"),
        ("lead_time", "VARCHAR(120) DEFAULT '7-10 days from PO/LC to vessel loading'"),
        ("payment_terms", "VARCHAR(160) DEFAULT 'T/T or irrevocable LC at sight'"),
    ]
    try:
        if IS_POSTGRES:
            with engine.begin() as conn:
                for col, ddl in new_cols:
                    conn.execute(text(f"ALTER TABLE sender_profiles ADD COLUMN IF NOT EXISTS {col} {ddl};"))
        else:
            with engine.begin() as conn:
                existing = {
                    row[1]
                    for row in conn.execute(text("PRAGMA table_info(sender_profiles);")).fetchall()
                }
                if existing:
                    for col, ddl in new_cols:
                        if col not in existing:
                            conn.execute(text(f"ALTER TABLE sender_profiles ADD COLUMN {col} {ddl};"))
    except Exception as exc:
        logger.warning("Could not run additive sender_profiles migration: %s", exc)


def _ensure_hs_product_columns() -> None:
    """Idempotently adds hs_products.google_sheet_id on existing SQLite/Postgres databases."""
    try:
        if IS_POSTGRES:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE hs_products ADD COLUMN IF NOT EXISTS google_sheet_id VARCHAR(240);"))
        else:
            with engine.begin() as conn:
                existing = {
                    row[1]
                    for row in conn.execute(text("PRAGMA table_info(hs_products);")).fetchall()
                }
                if existing and "google_sheet_id" not in existing:
                    conn.execute(text("ALTER TABLE hs_products ADD COLUMN google_sheet_id VARCHAR(240);"))
    except Exception as exc:
        logger.warning("Could not run additive hs_products migration: %s", exc)


def init_db() -> None:
    """Creates tables safely (idempotent) and enables pg_trgm on Postgres when available."""
    from app.db import models  # noqa: F401 — ensure all models registered on Base.metadata
    from app.db import outreach_models  # noqa: F401 — ensure outreach tables registered

    Base.metadata.create_all(bind=engine)
    _ensure_sender_profile_columns()
    _ensure_hs_product_columns()

    if IS_POSTGRES:
        try:
            with engine.begin() as conn:
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm;"))
        except Exception as exc:
            logger.warning("Could not enable pg_trgm extension: %s", exc)


def check_db_health() -> dict:
    dialect = "postgresql" if IS_POSTGRES else "sqlite"
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"connected": True, "dialect": dialect}
    except Exception as exc:
        return {"connected": False, "dialect": dialect, "error": str(exc)[:140]}
