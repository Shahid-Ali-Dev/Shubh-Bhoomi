# backend/app/services/outreach/sequence_engine.py
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, selectinload

from app.config import BREVO_SENDER_EMAIL
from app.db.models import Buyer, MarketTimeseries
from app.db.outreach_models import (
    EmailCampaign,
    EmailEvent,
    EmailMessage,
    EmailSequence,
    SenderProfile,
    SuppressionList,
)
from app.services.outreach.business_days import add_business_days, choose_gap_days
from app.services.outreach.draft_generator import (
    append_compliance_footer,
    format_plain_to_html,
    generate_sequence_drafts,
)
from app.services.outreach.email_provider import EmailProvider, get_email_provider
from app.services.smart_extractor import is_noise_domain
from app.utils import is_valid_email

OPT_OUT_RE = re.compile(
    r"\b(?:unsubscribe|remove\s+me|stop\s+emailing|do\s+not\s+contact|opt[\s-]?out|take\s+us\s+off)\b",
    re.I,
)

TERMINAL_STATUSES = {"replied", "completed_no_reply", "bounced", "unsubscribed"}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def is_placeholder_sender_email(email: str) -> bool:
    em = (email or "").strip().lower()
    return (not em) or em.endswith("@example.com") or em.endswith("@yourdomain.com")


def resolve_sender_email(profile_email: str) -> str:
    """Prefers a real saved profile email, falling back to BREVO_SENDER_EMAIL when blank or @example.com."""
    prof_clean = (profile_email or "").strip()
    if prof_clean and not is_placeholder_sender_email(prof_clean):
        return prof_clean
    return (BREVO_SENDER_EMAIL or "").strip()


def get_or_create_sender_profile(db: Session) -> SenderProfile:
    prof = db.scalar(select(SenderProfile).order_by(SenderProfile.id.asc()).limit(1))
    if prof is None:
        prof = SenderProfile(sender_email=(BREVO_SENDER_EMAIL or "").strip())
        db.add(prof)
        db.commit()
        db.refresh(prof)
    elif is_placeholder_sender_email(prof.sender_email) and BREVO_SENDER_EMAIL:
        # Auto-heal legacy "exports@example.com" rows so .env BREVO_SENDER_EMAIL is caught immediately
        prof.sender_email = BREVO_SENDER_EMAIL.strip()
        db.commit()
        db.refresh(prof)
    return prof


def _log_event(
    db: Session,
    seq: EmailSequence,
    event_type: str,
    detail: str = "",
    touch_number: int = 0,
) -> None:
    db.add(
        EmailEvent(
            sequence_id=seq.id,
            campaign_id=seq.campaign_id,
            buyer_id=seq.buyer_id,
            event_type=event_type,
            touch_number=touch_number,
            detail=detail,
        )
    )


def is_suppressed(db: Session, email: str) -> Optional[SuppressionList]:
    em = (email or "").strip().lower()
    if not em or "@" not in em:
        return None
    dom = em.split("@", 1)[1]
    return db.scalar(
        select(SuppressionList).where(SuppressionList.value.in_([em, dom]))
    )


def add_suppression(
    db: Session,
    value: str,
    entry_type: str = "email",
    reason: str = "unsubscribed",
    source_detail: str = "",
) -> SuppressionList:
    norm = (value or "").strip().lower()
    existing = db.scalar(select(SuppressionList).where(SuppressionList.value == norm))
    if existing:
        return existing
    row = SuppressionList(
        entry_type=entry_type,
        value=norm,
        reason=reason,
        source_detail=source_detail,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _cancel_pending_drafts(db: Session, seq_id: int) -> None:
    msgs = db.scalars(
        select(EmailMessage).where(
            EmailMessage.sequence_id == seq_id,
            EmailMessage.direction == "outbound",
            EmailMessage.status.in_(["draft", "approved"]),
        )
    ).all()
    for m in msgs:
        m.status = "cancelled"


def _india_share_lookup(db: Session, hs_code: str) -> Dict[str, float]:
    rows = db.scalars(
        select(MarketTimeseries)
        .where(MarketTimeseries.hs_code == hs_code)
        .order_by(desc(MarketTimeseries.period_year))
    ).all()
    out: Dict[str, float] = {}
    for r in rows:
        if r.country_name not in out:
            out[r.country_name] = float(r.india_share_pct or 0.0)
    return out


def get_campaign_eligibility(
    db: Session,
    campaign: EmailCampaign,
    require_mx_valid: bool = False,
) -> dict:
    """Computes live enroll eligibility & exact skip reasons for a campaign's HS code."""
    total_hs = int(
        db.scalar(select(func.count(Buyer.id)).where(Buyer.hs_code == campaign.hs_code)) or 0
    )
    all_with_email = db.scalars(
        select(Buyer).where(Buyer.hs_code == campaign.hs_code, Buyer.primary_email != "")
    ).all()
    existing_ids = set(
        db.scalars(
            select(EmailSequence.buyer_id).where(EmailSequence.campaign_id == campaign.id)
        ).all()
    )
    skipped_counts: Dict[str, int] = {
        "invalid_email": 0,
        "mx_invalid": 0,
        "noise_domain": 0,
        "foreign_phone_flag": 0,
        "suppressed": 0,
    }
    eligible_unenrolled = 0
    already_enrolled = len(existing_ids)

    for buyer in all_with_email:
        if buyer.id in existing_ids:
            continue
        email = (buyer.primary_email or "").strip().lower()
        if not is_valid_email(email):
            skipped_counts["invalid_email"] += 1
            continue
        if buyer.primary_email_mx_valid is False:
            skipped_counts["mx_invalid"] += 1
            continue
        if require_mx_valid and buyer.primary_email_mx_valid is not True:
            skipped_counts["mx_invalid"] += 1
            continue
        if buyer.website_url and is_noise_domain(buyer.website_url):
            skipped_counts["noise_domain"] += 1
            continue
        if "foreign phone" in (buyer.buyer_fit_notes or "").lower():
            skipped_counts["foreign_phone_flag"] += 1
            continue
        if is_suppressed(db, email):
            skipped_counts["suppressed"] += 1
            continue
        eligible_unenrolled += 1

    return {
        "total_buyers_hs": total_hs,
        "with_email": len(all_with_email),
        "already_enrolled": already_enrolled,
        "eligible_unenrolled": eligible_unenrolled,
        "skipped_total": sum(skipped_counts.values()),
        "skipped_counts": {k: v for k, v in skipped_counts.items() if v > 0},
    }


def enroll_buyers_into_campaign(
    db: Session,
    campaign: EmailCampaign,
    buyer_ids: Optional[List[int]] = None,
    auto_select_limit: int = 100,
    require_mx_valid: bool = False,
    include_flagged: bool = False,
    use_llm: bool = True,
) -> dict:
    """
    Enrolls verified un-enrolled buyers into a campaign, excluding already-enrolled leads
    BEFORE applying batch limit so subsequent runs always enroll the next fresh batch.
    """
    sender = get_or_create_sender_profile(db)
    existing_ids = set(
        db.scalars(
            select(EmailSequence.buyer_id).where(EmailSequence.campaign_id == campaign.id)
        ).all()
    )

    if buyer_ids:
        buyers = db.scalars(select(Buyer).where(Buyer.id.in_(buyer_ids))).all()
    else:
        q = select(Buyer).where(Buyer.primary_email != "", Buyer.hs_code == campaign.hs_code)
        if existing_ids:
            q = q.where(Buyer.id.notin_(existing_ids))
        if require_mx_valid:
            q = q.where(Buyer.primary_email_mx_valid.is_(True))
        # Fetch a slightly wider pool when filtering out bad records so we fill the requested batch
        fetch_cap = min(2000, max(auto_select_limit * 3, auto_select_limit + 50))
        buyers = db.scalars(
            q.order_by(desc(Buyer.ml_fit_prob), desc(Buyer.fit_score_rule)).limit(fetch_cap)
        ).all()

    india_shares = _india_share_lookup(db, campaign.hs_code)

    enrolled = 0
    skipped: List[dict] = []
    skipped_breakdown: Dict[str, int] = {}

    def _skip(bid: int, reason: str) -> None:
        skipped.append({"buyer_id": bid, "reason": reason})
        bucket = reason.split(":", 1)[0]
        skipped_breakdown[bucket] = skipped_breakdown.get(bucket, 0) + 1

    for buyer in buyers:
        if not buyer_ids and enrolled >= auto_select_limit:
            break
        email = (buyer.primary_email or "").strip().lower()
        if buyer.id in existing_ids:
            _skip(buyer.id, "already_enrolled")
            continue
        if not is_valid_email(email):
            _skip(buyer.id, "invalid_email")
            continue
        if buyer.primary_email_mx_valid is False:
            _skip(buyer.id, "mx_invalid")
            continue
        if buyer.website_url and is_noise_domain(buyer.website_url):
            _skip(buyer.id, "noise_domain")
            continue
        if not include_flagged and "foreign phone" in (buyer.buyer_fit_notes or "").lower():
            _skip(buyer.id, "foreign_phone_flag")
            continue
        sup = is_suppressed(db, email)
        if sup:
            _skip(buyer.id, f"suppressed:{sup.reason}")
            continue

        seq = EmailSequence(
            campaign_id=campaign.id,
            buyer_id=buyer.id,
            recipient_email=email,
            recipient_domain=email.split("@", 1)[1],
            company_name=buyer.company_name,
            country=buyer.country,
            status="draft",
            current_touch=0,
            max_touches=campaign.max_touches,
        )
        db.add(seq)
        db.flush()

        drafts, model_used = generate_sequence_drafts(
            buyer=buyer,
            campaign=campaign,
            sender=sender,
            india_share_pct=india_shares.get(buyer.country, 0.0),
            use_llm=use_llm,
        )
        for d in drafts:
            db.add(
                EmailMessage(
                    sequence_id=seq.id,
                    campaign_id=campaign.id,
                    buyer_id=buyer.id,
                    direction="outbound",
                    touch_number=d["touch_number"],
                    subject=d["subject"],
                    body_text=d["body_text"],
                    provider="dry_run" if campaign.dry_run else "brevo",
                    status="draft",
                    model_used=model_used,
                    lint_warnings_json=json.dumps(d["lint_warnings"]),
                )
            )
        _log_event(db, seq, "drafted", f"Generated {len(drafts)} draft(s) via {model_used}", touch_number=0)
        buyer.outreach_status = "draft"
        existing_ids.add(buyer.id)
        enrolled += 1

    db.commit()
    return {
        "campaign_id": campaign.id,
        "enrolled": enrolled,
        "skipped": skipped,
        "skipped_breakdown": skipped_breakdown,
    }


def approve_campaign_sequences(
    db: Session,
    campaign: EmailCampaign,
    sequence_ids: Optional[List[int]] = None,
    start_now_utc: Optional[datetime] = None,
) -> dict:
    """Moves draft sequences & messages to approved/scheduled and activates the campaign."""
    now = _ensure_utc(start_now_utc) or _utcnow()
    q = select(EmailSequence).where(
        EmailSequence.campaign_id == campaign.id,
        EmailSequence.status == "draft",
    )
    if sequence_ids:
        q = q.where(EmailSequence.id.in_(sequence_ids))
    seqs = db.scalars(q).all()

    approved_cnt = 0
    for idx, seq in enumerate(seqs):
        if is_suppressed(db, seq.recipient_email):
            seq.status = "unsubscribed"
            seq.stop_reason = "Matched global suppression list before approval"
            _cancel_pending_drafts(db, seq.id)
            _log_event(db, seq, "suppressed", seq.stop_reason)
            continue

        seq.status = "scheduled"
        # Stagger initial sends slightly (2 min apart) to avoid burstiness
        seq.next_send_at = now + timedelta(minutes=idx * 2) if start_now_utc else now
        msgs = db.scalars(
            select(EmailMessage).where(
                EmailMessage.sequence_id == seq.id,
                EmailMessage.direction == "outbound",
                EmailMessage.status == "draft",
            )
        ).all()
        for m in msgs:
            m.status = "approved"
        _log_event(db, seq, "approved", f"Scheduled Touch 1 for {seq.next_send_at.isoformat()}", touch_number=1)
        buyer = db.get(Buyer, seq.buyer_id)
        if buyer:
            buyer.outreach_status = "scheduled"
        approved_cnt += 1

    if approved_cnt > 0 and campaign.status == "draft":
        campaign.status = "active"
    db.commit()
    return {"campaign_id": campaign.id, "approved_count": approved_cnt, "campaign_status": campaign.status}


def _count_sent_today(db: Session, campaign_id: int, now: datetime) -> int:
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return int(
        db.scalar(
            select(func.count(EmailMessage.id)).where(
                EmailMessage.campaign_id == campaign_id,
                EmailMessage.direction == "outbound",
                EmailMessage.status.in_(["sent", "delivered", "opened", "clicked"]),
                EmailMessage.sent_at >= day_start,
            )
        )
        or 0
    )


def _count_domain_sent_today(db: Session, domain: str, now: datetime) -> int:
    if not domain:
        return 0
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    seq_ids = db.scalars(select(EmailSequence.id).where(EmailSequence.recipient_domain == domain)).all()
    if not seq_ids:
        return 0
    return int(
        db.scalar(
            select(func.count(EmailMessage.id)).where(
                EmailMessage.sequence_id.in_(seq_ids),
                EmailMessage.direction == "outbound",
                EmailMessage.status.in_(["sent", "delivered", "opened", "clicked"]),
                EmailMessage.sent_at >= day_start,
            )
        )
        or 0
    )


def process_due_sequences(
    db: Session,
    now_utc: Optional[datetime] = None,
    limit: int = 50,
    unsubscribe_base_url: str = "http://127.0.0.1:8000",
    provider_override: Optional[EmailProvider] = None,
) -> dict:
    """
    Core scheduler tick: finds due sequences (`scheduled` or `waiting_gap`),
    re-checks ALL stop rules right before send, enforces daily & per-domain caps,
    sends touch #N, and schedules next touch with 2-3 business day gap (or terminates at 5).
    """
    now = _ensure_utc(now_utc) or _utcnow()
    sender = get_or_create_sender_profile(db)

    due_seqs = db.scalars(
        select(EmailSequence)
        .options(selectinload(EmailSequence.campaign))
        .where(
            EmailSequence.status.in_(["scheduled", "waiting_gap"]),
            EmailSequence.next_send_at <= now,
        )
        .order_by(EmailSequence.next_send_at.asc())
        .limit(limit)
    ).all()

    sent_count = 0
    stopped_count = 0
    deferred_count = 0
    failed_count = 0
    details: List[dict] = []

    for seq in due_seqs:
        camp = seq.campaign
        if camp is None or camp.status != "active":
            deferred_count += 1
            continue

        # Stop rule 1: Global suppression list
        sup = is_suppressed(db, seq.recipient_email)
        if sup:
            seq.status = "unsubscribed"
            seq.stop_reason = f"Suppressed ({sup.reason})"
            seq.next_send_at = None
            _cancel_pending_drafts(db, seq.id)
            _log_event(db, seq, "suppressed", seq.stop_reason)
            stopped_count += 1
            continue

        # Stop rule 2: Reply already exists (defense in depth)
        has_inbound = db.scalar(
            select(EmailMessage.id).where(
                EmailMessage.sequence_id == seq.id,
                EmailMessage.direction == "inbound",
            )
        )
        if seq.replied_at is not None or has_inbound is not None:
            seq.status = "replied"
            seq.stop_reason = "Reply already recorded"
            seq.next_send_at = None
            _cancel_pending_drafts(db, seq.id)
            _log_event(db, seq, "auto_stopped_reply", seq.stop_reason)
            stopped_count += 1
            continue

        # Stop rule 3: Max touches (5) already reached
        if seq.current_touch >= seq.max_touches:
            seq.status = "completed_no_reply"
            seq.stop_reason = f"Completed {seq.max_touches}/{seq.max_touches} emails with no response"
            seq.next_send_at = None
            _cancel_pending_drafts(db, seq.id)
            _log_event(db, seq, "auto_stopped_max_touches", seq.stop_reason, touch_number=seq.current_touch)
            stopped_count += 1
            continue

        # Cap check: daily campaign limit + per-domain limit
        if _count_sent_today(db, camp.id, now) >= camp.daily_send_cap:
            deferred_count += 1
            details.append({"sequence_id": seq.id, "action": "deferred_daily_cap"})
            continue
        if _count_domain_sent_today(db, seq.recipient_domain, now) >= camp.per_domain_daily_cap:
            deferred_count += 1
            details.append({"sequence_id": seq.id, "action": "deferred_domain_cap"})
            continue

        next_touch = seq.current_touch + 1
        msg = db.scalar(
            select(EmailMessage).where(
                EmailMessage.sequence_id == seq.id,
                EmailMessage.direction == "outbound",
                EmailMessage.touch_number == next_touch,
            )
        )
        if msg is None:
            seq.status = "completed_no_reply"
            seq.stop_reason = "No remaining draft message"
            seq.next_send_at = None
            stopped_count += 1
            continue

        unsub_url = f"{unsubscribe_base_url.rstrip('/')}/api/unsubscribe/{seq.unsubscribe_token}"
        full_text = append_compliance_footer(msg.body_text, sender, unsub_url)
        full_html = format_plain_to_html(full_text)
        headers = {
            "List-Unsubscribe": f"<{unsub_url}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        }
        if seq.thread_root_message_id:
            headers["In-Reply-To"] = seq.thread_root_message_id
            headers["References"] = seq.thread_root_message_id

        provider = get_email_provider(campaign_dry_run=camp.dry_run, override=provider_override)
        res = provider.send_email(
            sender_name=sender.sender_name,
            sender_email=sender.sender_email,
            reply_to_email=sender.reply_to_email or sender.sender_email,
            to_email=seq.recipient_email,
            to_name=seq.company_name,
            subject=msg.subject,
            body_text=full_text,
            body_html=full_html,
            headers=headers,
            tags=[f"camp:{camp.id}", f"seq:{seq.id}", f"touch:{next_touch}"],
        )

        if not res.ok:
            msg.status = "failed"
            msg.error_message = res.error
            _log_event(db, seq, "error", f"Touch {next_touch} failed: {res.error}", touch_number=next_touch)
            failed_count += 1
            details.append({"sequence_id": seq.id, "action": "failed", "error": res.error})
            continue

        msg.provider = res.provider
        msg.provider_message_id = res.message_id
        msg.in_reply_to = seq.thread_root_message_id
        msg.status = "sent"
        msg.sent_at = now
        if not seq.thread_root_message_id and res.message_id:
            seq.thread_root_message_id = res.message_id

        seq.current_touch = next_touch
        seq.last_sent_at = now
        buyer = db.get(Buyer, seq.buyer_id)

        if next_touch >= seq.max_touches:
            seq.status = "completed_no_reply"
            seq.next_send_at = None
            seq.stop_reason = f"Completed {seq.max_touches}/{seq.max_touches} emails with no response"
            _log_event(db, seq, "sent", f"Touch {next_touch}/{seq.max_touches} sent via {res.provider}", touch_number=next_touch)
            _log_event(db, seq, "auto_stopped_max_touches", seq.stop_reason, touch_number=next_touch)
            if buyer:
                buyer.outreach_status = "completed_no_reply"
        else:
            gap_days = choose_gap_days(camp.min_business_days, camp.max_business_days, seed_int=seq.id + next_touch)
            next_dt = add_business_days(
                now,
                business_days=gap_days,
                country=seq.country,
                snap_to_business_hours=True,
                minute_jitter=(seq.id * 17 + next_touch * 11),
            )
            seq.status = "waiting_gap"
            seq.next_send_at = next_dt
            _log_event(
                db,
                seq,
                "sent",
                f"Touch {next_touch}/{seq.max_touches} sent via {res.provider}; next follow-up in {gap_days} business day(s) ({next_dt.strftime('%Y-%m-%d %H:%M UTC')})",
                touch_number=next_touch,
            )
            if buyer:
                buyer.outreach_status = f"follow_up_{next_touch}"

        sent_count += 1
        details.append({
            "sequence_id": seq.id,
            "touch": next_touch,
            "status": seq.status,
            "provider": res.provider,
            "next_send_at": seq.next_send_at.isoformat() if seq.next_send_at else None,
        })

    db.commit()
    return {
        "processed_at": now.isoformat(),
        "due_checked": len(due_seqs),
        "sent": sent_count,
        "stopped": stopped_count,
        "deferred": deferred_count,
        "failed": failed_count,
        "details": details,
    }


def record_inbound_reply(
    db: Session,
    *,
    sequence_id: Optional[int] = None,
    from_email: str = "",
    in_reply_to: str = "",
    subject: str = "",
    body_text: str = "",
    received_at: Optional[datetime] = None,
) -> Optional[dict]:
    """
    Matches an inbound reply to its sequence, records message history, stops follow-ups
    IMMEDIATELY, and auto-suppresses if opt-out language is detected.
    """
    ts = _ensure_utc(received_at) or _utcnow()
    seq: Optional[EmailSequence] = None
    if sequence_id is not None:
        seq = db.get(EmailSequence, sequence_id)
    if seq is None and in_reply_to:
        matched_msg = db.scalar(
            select(EmailMessage).where(EmailMessage.provider_message_id == in_reply_to.strip())
        )
        if matched_msg:
            seq = db.get(EmailSequence, matched_msg.sequence_id)
    if seq is None and from_email:
        seq = db.scalar(
            select(EmailSequence)
            .where(func.lower(EmailSequence.recipient_email) == from_email.strip().lower())
            .order_by(desc(EmailSequence.updated_at))
            .limit(1)
        )
    if seq is None:
        return None

    is_optout = bool(OPT_OUT_RE.search(f"{subject} {body_text}"))
    db.add(
        EmailMessage(
            sequence_id=seq.id,
            campaign_id=seq.campaign_id,
            buyer_id=seq.buyer_id,
            direction="inbound",
            touch_number=0,
            subject=subject or f"Re: {seq.company_name}",
            body_text=body_text,
            provider="webhook",
            in_reply_to=in_reply_to,
            status="received",
            replied_at=ts,
        )
    )
    seq.replied_at = ts
    seq.next_send_at = None
    _cancel_pending_drafts(db, seq.id)

    buyer = db.get(Buyer, seq.buyer_id)
    if is_optout:
        seq.status = "unsubscribed"
        seq.stop_reason = "Recipient requested opt-out in reply"
        add_suppression(db, seq.recipient_email, reason="reply_optout", source_detail=body_text[:200])
        _log_event(db, seq, "unsubscribed", seq.stop_reason)
        if buyer:
            buyer.outreach_status = "unsubscribed"
    else:
        seq.status = "replied"
        seq.stop_reason = "Reply received — follow-ups automatically stopped"
        _log_event(db, seq, "replied", seq.stop_reason)
        if buyer:
            buyer.outreach_status = "replied"

    db.commit()
    return {
        "sequence_id": seq.id,
        "status": seq.status,
        "opt_out_detected": is_optout,
        "stop_reason": seq.stop_reason,
    }


def record_bounce_or_unsubscribe(
    db: Session,
    *,
    token: Optional[str] = None,
    email: Optional[str] = None,
    reason: str = "unsubscribed",
    detail: str = "",
) -> Optional[dict]:
    seq: Optional[EmailSequence] = None
    if token:
        seq = db.scalar(select(EmailSequence).where(EmailSequence.unsubscribe_token == token))
    if seq is None and email:
        seq = db.scalar(
            select(EmailSequence)
            .where(func.lower(EmailSequence.recipient_email) == email.strip().lower())
            .order_by(desc(EmailSequence.updated_at))
            .limit(1)
        )

    target_email = (seq.recipient_email if seq else (email or "")).strip().lower()
    if target_email:
        add_suppression(db, target_email, reason=reason, source_detail=detail)

    if seq is None:
        return {"email": target_email, "suppressed": bool(target_email), "sequence_id": None}

    seq.status = "bounced" if "bounce" in reason else "unsubscribed"
    seq.stop_reason = detail or f"Stopped due to {reason}"
    seq.next_send_at = None
    _cancel_pending_drafts(db, seq.id)
    _log_event(db, seq, seq.status, seq.stop_reason)

    buyer = db.get(Buyer, seq.buyer_id)
    if buyer:
        buyer.outreach_status = seq.status
    db.commit()
    return {"sequence_id": seq.id, "email": target_email, "status": seq.status}


def get_campaign_analytics(db: Session, campaign_id: int) -> Optional[dict]:
    camp = db.get(EmailCampaign, campaign_id)
    if not camp:
        return None
    seqs = db.scalars(select(EmailSequence).where(EmailSequence.campaign_id == campaign_id)).all()
    by_status: Dict[str, int] = {}
    for s in seqs:
        by_status[s.status] = by_status.get(s.status, 0) + 1

    outbound_sent = int(
        db.scalar(
            select(func.count(EmailMessage.id)).where(
                EmailMessage.campaign_id == campaign_id,
                EmailMessage.direction == "outbound",
                EmailMessage.status.in_(["sent", "delivered", "opened", "clicked"]),
            )
        )
        or 0
    )
    opened = int(
        db.scalar(
            select(func.count(EmailMessage.id)).where(
                EmailMessage.campaign_id == campaign_id,
                EmailMessage.direction == "outbound",
                EmailMessage.opened_at.is_not(None),
            )
        )
        or 0
    )
    total_seq = len(seqs)
    replied = by_status.get("replied", 0)
    bounced = by_status.get("bounced", 0)
    unsub = by_status.get("unsubscribed", 0)

    return {
        "campaign_id": camp.id,
        "name": camp.name,
        "status": camp.status,
        "dry_run": camp.dry_run,
        "total_sequences": total_seq,
        "emails_sent": outbound_sent,
        "opened_messages": opened,
        "replied_sequences": replied,
        "completed_no_reply": by_status.get("completed_no_reply", 0),
        "bounced_sequences": bounced,
        "unsubscribed_sequences": unsub,
        "reply_rate_pct": round((replied / total_seq) * 100, 1) if total_seq else 0.0,
        "bounce_rate_pct": round((bounced / total_seq) * 100, 1) if total_seq else 0.0,
        "by_status": by_status,
    }


def serialize_sequence(seq: EmailSequence, include_messages: bool = False) -> dict:
    out = {
        "id": seq.id,
        "campaign_id": seq.campaign_id,
        "buyer_id": seq.buyer_id,
        "company_name": seq.company_name,
        "country": seq.country,
        "recipient_email": seq.recipient_email,
        "status": seq.status,
        "current_touch": seq.current_touch,
        "max_touches": seq.max_touches,
        "next_send_at": seq.next_send_at.isoformat() if seq.next_send_at else None,
        "last_sent_at": seq.last_sent_at.isoformat() if seq.last_sent_at else None,
        "replied_at": seq.replied_at.isoformat() if seq.replied_at else None,
        "stop_reason": seq.stop_reason,
        "updated_at": seq.updated_at.isoformat() if seq.updated_at else None,
    }
    if include_messages:
        out["messages"] = [
            {
                "id": m.id,
                "direction": m.direction,
                "touch_number": m.touch_number,
                "subject": m.subject,
                "body_text": m.body_text,
                "provider": m.provider,
                "status": m.status,
                "model_used": m.model_used,
                "lint_warnings": json.loads(m.lint_warnings_json or "[]"),
                "sent_at": m.sent_at.isoformat() if m.sent_at else None,
                "opened_at": m.opened_at.isoformat() if m.opened_at else None,
                "replied_at": m.replied_at.isoformat() if m.replied_at else None,
                "error_message": m.error_message,
            }
            for m in seq.messages
        ]
        out["events"] = [
            {
                "id": e.id,
                "event_type": e.event_type,
                "touch_number": e.touch_number,
                "detail": e.detail,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in seq.events[:50]
        ]
    return out
