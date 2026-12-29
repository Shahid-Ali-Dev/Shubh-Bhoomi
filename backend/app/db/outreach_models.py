# backend/app/db/outreach_models.py
import secrets
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_token() -> str:
    return secrets.token_urlsafe(24)


class SenderProfile(Base):
    __tablename__ = "sender_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_name: Mapped[str] = mapped_column(String(200), default="Shubh Bhoomi Exports")
    sender_name: Mapped[str] = mapped_column(String(160), default="Export Sales Team")
    sender_title: Mapped[str] = mapped_column(String(120), default="Export Manager")
    sender_email: Mapped[str] = mapped_column(String(260), default="exports@example.com")
    reply_to_email: Mapped[str] = mapped_column(String(260), default="")
    phone_whatsapp: Mapped[str] = mapped_column(String(80), default="")
    website_url: Mapped[str] = mapped_column(String(260), default="")
    linkedin_url: Mapped[str] = mapped_column(String(260), default="")
    company_oneliner: Mapped[str] = mapped_column(
        String(300), default="Direct Indian exporter of industrial chemicals & gum powders"
    )
    physical_address: Mapped[str] = mapped_column(
        String(360), default="New Delhi, India (Update physical address in Sender Profile)"
    )
    ports_of_loading: Mapped[str] = mapped_column(String(160), default="Mundra / Pipavav, India")
    certifications: Mapped[str] = mapped_column(String(200), default="COA, SDS/MSDS, SGS inspection")
    packaging_specs: Mapped[str] = mapped_column(String(200), default="25 kg / 50 kg PP bags, 20-ft FCL")
    moq: Mapped[str] = mapped_column(String(120), default="1 × 20-ft FCL (24–25 MT)")
    sample_policy: Mapped[str] = mapped_column(String(200), default="Batch COA & lab sample available before order")
    lead_time: Mapped[str] = mapped_column(String(120), default="7–10 days from PO/LC to vessel loading")
    payment_terms: Mapped[str] = mapped_column(String(160), default="T/T or irrevocable LC at sight")
    signature: Mapped[str] = mapped_column(
        Text,
        default="Best regards,\nExport Sales Team\nShubh Bhoomi | New Delhi, India",
    )
    default_daily_cap: Mapped[int] = mapped_column(Integer, default=25)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class EmailCampaign(Base):
    __tablename__ = "email_campaigns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(220), nullable=False)
    hs_code: Mapped[str] = mapped_column(String(8), default="281511", index=True)
    product_name: Mapped[str] = mapped_column(String(260), default="Solid Caustic Soda Flakes (NaOH 99%)")
    tone: Mapped[str] = mapped_column(String(40), default="formal_procurement")
    language: Mapped[str] = mapped_column(String(12), default="en")
    max_touches: Mapped[int] = mapped_column(Integer, default=5)
    min_business_days: Mapped[int] = mapped_column(Integer, default=2)
    max_business_days: Mapped[int] = mapped_column(Integer, default=3)
    daily_send_cap: Mapped[int] = mapped_column(Integer, default=25)
    per_domain_daily_cap: Mapped[int] = mapped_column(Integer, default=2)
    dry_run: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)  # draft|active|paused|completed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    sequences: Mapped[list["EmailSequence"]] = relationship(
        back_populates="campaign", cascade="all, delete-orphan"
    )


class EmailSequence(Base):
    __tablename__ = "email_sequences"
    __table_args__ = (
        UniqueConstraint("campaign_id", "buyer_id", name="uq_campaign_buyer_seq"),
        Index("ix_seq_status_next_send", "status", "next_send_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    campaign_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("email_campaigns.id", ondelete="CASCADE"), index=True
    )
    buyer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buyers.id", ondelete="CASCADE"), index=True
    )
    recipient_email: Mapped[str] = mapped_column(String(260), index=True, nullable=False)
    recipient_domain: Mapped[str] = mapped_column(String(180), index=True, default="")
    company_name: Mapped[str] = mapped_column(String(260), default="")
    country: Mapped[str] = mapped_column(String(100), default="")

    # draft | approved | scheduled | waiting_gap | replied | completed_no_reply | bounced | unsubscribed | paused
    status: Mapped[str] = mapped_column(String(28), default="draft", index=True)
    current_touch: Mapped[int] = mapped_column(Integer, default=0)
    max_touches: Mapped[int] = mapped_column(Integer, default=5)
    next_send_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    replied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    stop_reason: Mapped[str] = mapped_column(String(240), default="")
    unsubscribe_token: Mapped[str] = mapped_column(String(64), unique=True, index=True, default=_new_token)
    thread_root_message_id: Mapped[str] = mapped_column(String(240), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    campaign: Mapped["EmailCampaign"] = relationship(back_populates="sequences")
    messages: Mapped[list["EmailMessage"]] = relationship(
        back_populates="sequence", cascade="all, delete-orphan", order_by="EmailMessage.touch_number, EmailMessage.id"
    )
    events: Mapped[list["EmailEvent"]] = relationship(
        back_populates="sequence", cascade="all, delete-orphan", order_by="EmailEvent.id.desc()"
    )


class EmailMessage(Base):
    __tablename__ = "email_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sequence_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("email_sequences.id", ondelete="CASCADE"), index=True
    )
    campaign_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    buyer_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    direction: Mapped[str] = mapped_column(String(12), default="outbound")  # outbound | inbound
    touch_number: Mapped[int] = mapped_column(Integer, default=1)  # 1..5 for outbound, 0 for inbound
    subject: Mapped[str] = mapped_column(String(320), default="")
    body_text: Mapped[str] = mapped_column(Text, default="")
    provider: Mapped[str] = mapped_column(String(24), default="dry_run")  # brevo | dry_run | webhook
    provider_message_id: Mapped[str] = mapped_column(String(260), index=True, default="")
    in_reply_to: Mapped[str] = mapped_column(String(260), default="")
    status: Mapped[str] = mapped_column(
        String(24), default="draft", index=True
    )  # draft|approved|sent|delivered|opened|clicked|bounced|received|failed|cancelled
    model_used: Mapped[str] = mapped_column(String(100), default="")
    lint_warnings_json: Mapped[str] = mapped_column(Text, default="[]")
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    opened_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    replied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    sequence: Mapped["EmailSequence"] = relationship(back_populates="messages")


class EmailEvent(Base):
    __tablename__ = "email_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sequence_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("email_sequences.id", ondelete="CASCADE"), index=True
    )
    campaign_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    buyer_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    touch_number: Mapped[int] = mapped_column(Integer, default=0)
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)

    sequence: Mapped["EmailSequence"] = relationship(back_populates="events")


class SuppressionList(Base):
    __tablename__ = "suppression_list"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entry_type: Mapped[str] = mapped_column(String(12), default="email")  # email | domain
    value: Mapped[str] = mapped_column(String(260), unique=True, index=True, nullable=False)
    reason: Mapped[str] = mapped_column(String(60), default="unsubscribed")
    source_detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
