# backend/tests/test_milestone3.py
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.db.outreach_models import (  # noqa: E402
    EmailCampaign,
    EmailMessage,
    EmailSequence,
    SuppressionList,
)
from app.db.repository import upsert_buyers_batch  # noqa: E402
from app.db.session import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services.outreach.business_days import add_business_days, business_days_between  # noqa: E402
from app.services.outreach.draft_generator import lint_email_draft  # noqa: E402
from app.services.outreach.sequence_engine import (  # noqa: E402
    approve_campaign_sequences,
    enroll_buyers_into_campaign,
    get_campaign_analytics,
    process_due_sequences,
    record_bounce_or_unsubscribe,
    record_inbound_reply,
)


@pytest.fixture()
def out_db():
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    db = TestingSession()
    try:
        yield db
    finally:
        db.close()
        eng.dispose()


def _create_campaign(db, **kwargs):
    camp = EmailCampaign(
        name=kwargs.get("name", "HS 281511 Africa Outreach"),
        hs_code="281511",
        product_name="Caustic Soda Flakes",
        max_touches=kwargs.get("max_touches", 5),
        min_business_days=kwargs.get("min_business_days", 2),
        max_business_days=kwargs.get("max_business_days", 3),
        daily_send_cap=kwargs.get("daily_send_cap", 25),
        per_domain_daily_cap=kwargs.get("per_domain_daily_cap", 2),
        dry_run=True,
        status="draft",
    )
    db.add(camp)
    db.commit()
    db.refresh(camp)
    return camp


def _seed_outreach_buyers(db):
    upsert_buyers_batch(
        db,
        [
            {
                "Company Name": "Acme Soapworks",
                "Country": "Nigeria",
                "Industry Sector": "Soap & Detergent",
                "Official Website": "https://acmesoap.ng/",
                "Website Status": "VERIFIED (HTTP 200)",
                "Email": "procurement@acmesoap.ng",
                "Buyer Fit / Notes": "Product match listed | Bulk / COA-ready | Bonus: Gum powder overlap",
                "_fit_score": 10,
                "_mx_results": {"procurement@acmesoap.ng": {"mx_valid": True, "confidence": 0.96}},
            },
            {
                "Company Name": "Nile Detergents",
                "Country": "Egypt",
                "Industry Sector": "Detergent",
                "Official Website": "https://niledet.eg/",
                "Website Status": "VERIFIED (HTTP 200)",
                "Email": "import@niledet.eg",
                "_fit_score": 9,
                "_mx_results": {"import@niledet.eg": {"mx_valid": True, "confidence": 0.95}},
            },
            {
                "Company Name": "BadMX Corp",
                "Country": "Tanzania",
                "Official Website": "https://badmx.co.tz/",
                "Email": "sales@badmx.co.tz",
                "_fit_score": 1,
                "_mx_results": {"sales@badmx.co.tz": {"mx_valid": False, "confidence": 0.1}},
            },
        ],
        hs_code="281511",
    )


def test_business_day_gap_skips_standard_and_mena_weekends():
    # Thursday 2026-12-31 12:00 UTC + 2 business days (Sat/Sun skipped) -> Monday 2027-01-04
    thu = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
    nxt_ng = add_business_days(thu, 2, country="Nigeria", snap_to_business_hours=True)
    assert nxt_ng.weekday() == 0  # Monday
    assert business_days_between(thu, nxt_ng, country="Nigeria") == 2

    # Thursday 2026-12-31 + 2 business days in Egypt (Fri/Sat weekend) -> Monday 2027-01-04
    # (Sun=1st biz day, Mon=2nd biz day)
    nxt_eg = add_business_days(thu, 2, country="Egypt", snap_to_business_hours=True)
    assert nxt_eg.weekday() == 0
    assert business_days_between(thu, nxt_eg, country="Egypt") == 2

    # Wednesday + 2 business days in Egypt -> Sunday (Thu=1, Fri/Sat skipped, Sun=2)
    wed = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
    nxt_eg_sun = add_business_days(wed, 2, country="Egypt", snap_to_business_hours=True)
    assert nxt_eg_sun.weekday() == 6  # Sunday


def test_draft_linter_catches_placeholders_and_spam():
    warns = lint_email_draft("URGENT OFFER FOR [COMPANY]", "Act now! {{first_name}} guaranteed profit. Hope this email finds you well.")
    assert any("ALL CAPS" in w for w in warns)
    assert any("placeholder" in w.lower() for w in warns)
    assert any("spam" in w.lower() for w in warns)
    assert any("ai/templated" in w.lower() for w in warns)
    assert lint_email_draft("Caustic Soda for Acme?", "Quick question — do you import directly into Apapa?") == []


def test_industry_specific_human_drafts_vary_and_have_zero_warnings(out_db):
    from app.services.outreach.draft_generator import _build_industry_human_drafts
    from app.services.outreach.sequence_engine import get_or_create_sender_profile

    _seed_outreach_buyers(out_db)
    camp = _create_campaign(out_db)
    sender = get_or_create_sender_profile(out_db)
    from app.db.models import Buyer
    soap_buyer = out_db.scalar(select(Buyer).where(Buyer.company_name == "Acme Soapworks"))
    drafts = _build_industry_human_drafts(soap_buyer, camp, sender, india_share_pct=32.8)
    assert len(drafts) == 5
    assert drafts[0]["model_used"] == "human_template:soap_detergent"
    assert "caking" in drafts[0]["body_text"].lower()
    assert all(len(d["lint_warnings"]) == 0 for d in drafts)


def test_sequence_stops_strictly_at_5_emails_with_business_day_gap(out_db):
    _seed_outreach_buyers(out_db)
    camp = _create_campaign(out_db, max_touches=5, min_business_days=2, max_business_days=3)

    enroll_res = enroll_buyers_into_campaign(out_db, camp, use_llm=False)
    # BadMX skipped automatically!
    assert enroll_res["enrolled"] == 2
    assert any(s["reason"] == "mx_invalid" for s in enroll_res["skipped"])

    t = datetime(2027, 1, 4, 10, 0, tzinfo=timezone.utc)
    approve_res = approve_campaign_sequences(out_db, camp, start_now_utc=t)
    assert approve_res["approved_count"] == 2

    sent_total = 0
    for step in range(1, 8):  # Try 7 ticks to guarantee a 6th email is NEVER sent
        res = process_due_sequences(out_db, now_utc=t)
        sent_total += res["sent"]
        # Advance clock past next_send_at
        seqs = out_db.scalars(select(EmailSequence).where(EmailSequence.next_send_at.is_not(None))).all()
        if not seqs:
            break
        t = max(s.next_send_at for s in seqs) + timedelta(minutes=5)

    assert sent_total == 10  # 2 buyers × 5 touches EXACTLY
    all_seqs = out_db.scalars(select(EmailSequence)).all()
    assert all(s.status == "completed_no_reply" for s in all_seqs)
    assert all(s.current_touch == 5 for s in all_seqs)


def test_sequence_stops_immediately_on_reply_and_optout(out_db):
    _seed_outreach_buyers(out_db)
    camp = _create_campaign(out_db)
    enroll_buyers_into_campaign(out_db, camp, use_llm=False)
    t0 = datetime(2027, 1, 4, 10, 0, tzinfo=timezone.utc)
    approve_campaign_sequences(out_db, camp, start_now_utc=t0)

    # Touch 1 sent to both
    res1 = process_due_sequences(out_db, now_utc=t0 + timedelta(minutes=10))
    assert res1["sent"] == 2

    seqs = out_db.scalars(select(EmailSequence).order_by(EmailSequence.id.asc())).all()
    acme_seq, nile_seq = seqs[0], seqs[1]

    # Acme replies positively -> stops immediately!
    r_pos = record_inbound_reply(
        out_db, sequence_id=acme_seq.id, body_text="Please share your COA and CFR Apapa quote."
    )
    assert r_pos["status"] == "replied"
    assert r_pos["opt_out_detected"] is False

    # Nile replies asking to unsubscribe -> suppressed globally!
    r_opt = record_inbound_reply(
        out_db, sequence_id=nile_seq.id, body_text="Please remove me and unsubscribe from your list."
    )
    assert r_opt["status"] == "unsubscribed"
    assert r_opt["opt_out_detected"] is True
    assert out_db.scalar(select(SuppressionList).where(SuppressionList.value == nile_seq.recipient_email)) is not None

    # Advance 30 days and run tick -> ZERO follow-ups sent!
    res_later = process_due_sequences(out_db, now_utc=t0 + timedelta(days=30))
    assert res_later["sent"] == 0

    cancelled_drafts = out_db.scalars(
        select(EmailMessage).where(EmailMessage.status == "cancelled")
    ).all()
    assert len(cancelled_drafts) == 8  # 4 remaining touches × 2 buyers cancelled


def test_outreach_api_and_unsubscribe_endpoint(out_db, monkeypatch):
    import app.routers.outreach as outreach_router

    monkeypatch.setattr(outreach_router, "verify_demo_passcode", lambda _p: None)
    _seed_outreach_buyers(out_db)

    def override_get_db():
        try:
            yield out_db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)

        r_c = client.post("/api/outreach/campaigns", json={"name": "Test Campaign", "dry_run": True})
        assert r_c.status_code == 201
        cid = r_c.json()["id"]

        r_en = client.post(f"/api/outreach/campaigns/{cid}/enroll", json={"use_llm": False})
        assert r_en.status_code == 200
        assert r_en.json()["enrolled"] == 2

        r_ap = client.post(f"/api/outreach/campaigns/{cid}/approve", json={})
        assert r_ap.status_code == 200
        assert r_ap.json()["approved_count"] == 2

        r_tick = client.post("/api/outreach/tick")
        assert r_tick.status_code == 200

        r_in = client.get("/api/outreach/inbox")
        assert r_in.status_code == 200
        assert len(r_in.json()["items"]) == 2

        # Public one-click unsubscribe token works
        seq = out_db.scalar(select(EmailSequence).limit(1))
        r_unsub = client.post(f"/api/unsubscribe/{seq.unsubscribe_token}")
        assert r_unsub.status_code == 200
        assert "Unsubscribed" in r_unsub.text

        analytics = get_campaign_analytics(out_db, cid)
        assert analytics["unsubscribed_sequences"] == 1

        # Bounce API helper stops remaining
        r_b = record_bounce_or_unsubscribe(out_db, email="procurement@acmesoap.ng", reason="hard_bounce")
        assert r_b["status"] in ("bounced", "unsubscribed")
    finally:
        app.dependency_overrides.clear()
