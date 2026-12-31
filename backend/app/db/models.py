# backend/app/db/models.py
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class HsProduct(Base):
    __tablename__ = "hs_products"

    hs_code: Mapped[str] = mapped_column(String(8), primary_key=True)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    product_name: Mapped[str] = mapped_column(String(300), nullable=False)
    keywords_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    sector_terms: Mapped[str] = mapped_column(String(300), default="")
    google_sheet_id: Mapped[Optional[str]] = mapped_column(String(240), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MarketTimeseries(Base):
    __tablename__ = "market_timeseries"
    __table_args__ = (
        UniqueConstraint("hs_code", "country_m49", "period_year", "flow_code", name="uq_market_period"),
        Index("ix_market_hs_period", "hs_code", "period_year"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hs_code: Mapped[str] = mapped_column(String(8), index=True, nullable=False)
    country_m49: Mapped[str] = mapped_column(String(8), nullable=False)
    country_name: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    period_year: Mapped[str] = mapped_column(String(4), index=True, nullable=False)
    flow_code: Mapped[str] = mapped_column(String(4), default="M")
    import_value_usd: Mapped[float] = mapped_column(Float, default=0.0)
    india_share_pct: Mapped[float] = mapped_column(Float, default=0.0)
    top_suppliers_text: Mapped[str] = mapped_column(Text, default="")
    top_suppliers_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    end_use: Mapped[str] = mapped_column(Text, default="")
    market_fit: Mapped[str] = mapped_column(Text, default="")
    api_endpoint_url: Mapped[str] = mapped_column(Text, default="")
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ResearchRun(Base):
    __tablename__ = "research_runs"

    job_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    hs_code: Mapped[str] = mapped_column(String(8), index=True, nullable=False)
    product_name: Mapped[str] = mapped_column(String(300), default="")
    period: Mapped[str] = mapped_column(String(4), default="2024")
    selection_mode: Mapped[str] = mapped_column(String(32), default="focus_markets")
    target_countries_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    buyers_per_country: Mapped[int] = mapped_column(Integer, default=3)
    max_total_buyers: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    status: Mapped[str] = mapped_column(String(20), index=True, default="queued")
    step: Mapped[str] = mapped_column(String(240), default="Queued")
    progress_pct: Mapped[int] = mapped_column(Integer, default=0)

    checkpoint_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    summary_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    request_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    runtime_sec: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    logs: Mapped[list["JobLog"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="JobLog.id"
    )
    snapshots: Mapped[list["BuyerSnapshot"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class JobLog(Base):
    __tablename__ = "job_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("research_runs.job_id", ondelete="CASCADE"), index=True
    )
    level: Mapped[str] = mapped_column(String(10), default="INFO")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped["ResearchRun"] = relationship(back_populates="logs")


class Buyer(Base):
    __tablename__ = "buyers"
    __table_args__ = (
        Index("ix_buyers_country_hs", "country", "hs_code"),
        Index("ix_buyers_domain_country", "canonical_domain", "country"),
        Index("ix_buyers_norm_name_country", "normalized_name", "country"),
        Index("ix_buyers_fit_score", "fit_score_rule"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hs_code: Mapped[str] = mapped_column(String(8), index=True, default="281511")
    company_name: Mapped[str] = mapped_column(String(260), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(260), index=True, nullable=False)
    canonical_domain: Mapped[str] = mapped_column(String(180), index=True, default="")
    country: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    industry_sector: Mapped[str] = mapped_column(String(260), default="")

    website_url: Mapped[str] = mapped_column(Text, default="")
    website_status: Mapped[str] = mapped_column(String(80), default="")
    http_code: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    contact_page_url: Mapped[str] = mapped_column(Text, default="")
    verification_source_url: Mapped[str] = mapped_column(Text, default="")
    source_urls_json: Mapped[list[str]] = mapped_column(JSON, default=list)

    # Primary contact mirrors (denormalized for fast sorting/filtering on 10k+ rows)
    primary_email: Mapped[str] = mapped_column(String(260), index=True, default="")
    primary_email_mx_valid: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    primary_phone: Mapped[str] = mapped_column(String(180), default="")
    primary_whatsapp: Mapped[str] = mapped_column(String(120), default="")

    # Scoring & ML fields (ML fields populated in Milestone 2)
    buyer_fit_notes: Mapped[str] = mapped_column(Text, default="")
    fit_score_rule: Mapped[float] = mapped_column(Float, default=0.0)
    ml_fit_prob: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    ml_tier: Mapped[Optional[str]] = mapped_column(String(16), index=True, nullable=True)
    ml_explanation_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)

    # Entity verification & dedup
    entity_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    gleif_lei: Mapped[str] = mapped_column(String(32), default="")
    potential_duplicate_of_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    scrape_meta_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    # Active-learning human review label: qualified | disqualified | duplicate | null
    human_label: Mapped[Optional[str]] = mapped_column(String(24), index=True, nullable=True)
    human_label_note: Mapped[str] = mapped_column(Text, default="")

    # Outreach status mirror (full thread tables arrive in Milestone 3)
    outreach_status: Mapped[str] = mapped_column(String(32), index=True, default="not_contacted")

    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    contacts: Mapped[list["BuyerContact"]] = relationship(
        back_populates="buyer", cascade="all, delete-orphan"
    )
    snapshots: Mapped[list["BuyerSnapshot"]] = relationship(
        back_populates="buyer", cascade="all, delete-orphan", order_by="BuyerSnapshot.id.desc()"
    )


class BuyerContact(Base):
    __tablename__ = "buyer_contacts"
    __table_args__ = (
        UniqueConstraint("buyer_id", "contact_type", "normalized_value", name="uq_buyer_contact"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    buyer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buyers.id", ondelete="CASCADE"), index=True
    )
    contact_type: Mapped[str] = mapped_column(String(20), nullable=False)  # email | phone | whatsapp
    value: Mapped[str] = mapped_column(String(260), nullable=False)
    normalized_value: Mapped[str] = mapped_column(String(260), index=True, nullable=False)
    role_hint: Mapped[str] = mapped_column(String(60), default="")
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    mx_valid: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    mx_hosts: Mapped[str] = mapped_column(String(300), default="")
    is_disposable: Mapped[bool] = mapped_column(Boolean, default=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    source: Mapped[str] = mapped_column(String(60), default="website")
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    buyer: Mapped["Buyer"] = relationship(back_populates="contacts")


class BuyerSnapshot(Base):
    __tablename__ = "buyer_snapshots"
    __table_args__ = (
        Index("ix_snapshot_run_buyer", "job_id", "buyer_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("research_runs.job_id", ondelete="CASCADE"), index=True
    )
    buyer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buyers.id", ondelete="CASCADE"), index=True
    )
    is_new_in_run: Mapped[bool] = mapped_column(Boolean, default=False)
    website_status: Mapped[str] = mapped_column(String(80), default="")
    primary_email: Mapped[str] = mapped_column(String(260), default="")
    primary_phone: Mapped[str] = mapped_column(String(180), default="")
    primary_whatsapp: Mapped[str] = mapped_column(String(120), default="")
    fit_score_rule: Mapped[float] = mapped_column(Float, default=0.0)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped["ResearchRun"] = relationship(back_populates="snapshots")
    buyer: Mapped["Buyer"] = relationship(back_populates="snapshots")


class AiInsight(Base):
    __tablename__ = "ai_insights"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hs_code: Mapped[str] = mapped_column(String(8), index=True, nullable=False)
    product_name: Mapped[str] = mapped_column(String(300), default="")
    period: Mapped[str] = mapped_column(String(4), default="2024")
    job_id: Mapped[Optional[str]] = mapped_column(String(32), index=True, nullable=True)
    executive_summary: Mapped[str] = mapped_column(Text, default="")
    top_priority_market: Mapped[str] = mapped_column(Text, default="")
    outreach_priority_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    risks_and_gaps_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    thirty_day_plan_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    model_used: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
