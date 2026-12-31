# backend/tests/test_multi_hs.py
import os
import re
from datetime import datetime, timezone

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import AiInsight, Base, Buyer, HsProduct, MarketTimeseries, ResearchRun
from app.db.repository import (
    build_db_snapshot_payload,
    list_products_summary,
    upsert_buyer_record,
    upsert_hs_product,
)
from app.db.session import get_db
from app.services.excel import build_sources_df
from app.services.query_planner import plan_country_queries
from app.services.sheets import (
    SOURCES_HEADERS,
    _split_verified_vs_manual,
    build_index_rows,
    get_hs_tab_color,
    get_hs_tab_names,
    upsert_sources_df,
)
from app.utils import extract_sheet_id


@pytest.fixture()
def temp_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = Session()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def test_hs_tab_names_length_and_sanitization():
    caustic = get_hs_tab_names("281511")
    assert caustic["markets"] == "281511_Caustic_Markets"
    assert caustic["buyers"] == "281511_Caustic_Buyers"
    assert caustic["insights"] == "281511_Caustic_Insights"
    assert caustic["review"] == "281511_Caustic_Review"

    borax = get_hs_tab_names("2840")
    assert borax["buyers"] == "2840_Borax_Buyers"

    custom = get_hs_tab_names("284019", "Super/Long: Disodium*Tetraborate?[Decahydrate]")
    for title in custom.values():
        assert len(title) <= 31
        assert not re.search(r"[:\\/\?\*\[\]]", title)
        assert title.startswith("284019_")


def test_hs_tab_color_determinism():
    assert get_hs_tab_color("281511") == "0F766E"
    assert get_hs_tab_color("2840") == "D97706"
    assert get_hs_tab_color("130120") == "7C3AED"
    c1 = get_hs_tab_color("380891")
    c2 = get_hs_tab_color("380891")
    assert c1 == c2 and re.fullmatch(r"[0-9A-F]{6}", c1)


def test_extract_sheet_id():
    url = "https://docs.google.com/spreadsheets/d/1MXwrSgyuMpYeQDM3bBUyKkvpKJSK9EsnG9QSaKY39t0/edit#gid=0"
    assert extract_sheet_id(url) == "1MXwrSgyuMpYeQDM3bBUyKkvpKJSK9EsnG9QSaKY39t0"
    assert extract_sheet_id("  abc123_XYZ-9  ") == "abc123_XYZ-9"
    assert extract_sheet_id("") == ""


def test_sources_methodology_upsert_preserves_other_hs():
    # Legacy sheet had no 'HS Code' column (should default to 281511)
    legacy_existing = pd.DataFrame([
        {"Dataset": "Macro Import Values (2024)", "Source": "UN Comtrade", "URL": "https://comtrade.org", "Notes": "Caustic"},
        {"Dataset": "Cross-Verification Trade Portal", "Source": "WITS", "URL": "https://wits.worldbank.org", "Notes": "Caustic"},
    ])
    incoming_borax = pd.DataFrame([
        {"HS Code": "2840", "Dataset": "Macro Import Values (2024)", "Source": "UN Comtrade", "URL": "https://comtrade.org", "Notes": "Borax v1"},
    ])
    merged = upsert_sources_df(legacy_existing, incoming_borax, hs_code="2840")
    assert list(merged.columns) == SOURCES_HEADERS
    assert len(merged) == 3
    assert set(merged["HS Code"].tolist()) == {"281511", "2840"}

    # Re-upserting 2840 replaces only matching (2840, Dataset) row
    updated_borax = pd.DataFrame([
        {"HS Code": "2840", "Dataset": "Macro Import Values (2024)", "Source": "UN Comtrade", "URL": "https://comtrade.org", "Notes": "Borax v2"},
    ])
    merged2 = upsert_sources_df(merged, updated_borax, hs_code="2840")
    assert len(merged2) == 3
    borax_note = merged2.loc[merged2["HS Code"] == "2840", "Notes"].iloc[0]
    assert borax_note == "Borax v2"


def test_build_index_rows_hyperlinks_and_empty_review():
    rows = build_index_rows([
        {
            "hs_code": "281511",
            "product": "Caustic Soda",
            "markets_count": 3,
            "buyers_count": 100,
            "review_count": 0,
            "period": "2024",
            "total_import_usd": 93671736,
            "gids": {"markets": 11, "buyers": 22, "insights": 33},
        },
        {
            "hs_code": "2840",
            "product": "Borax",
            "markets_count": 5,
            "buyers_count": 40,
            "review_count": 6,
            "period": "2024",
            "total_import_usd": 12000000,
            "gids": {"markets": 44, "buyers": 55, "review": 66, "insights": 77},
        },
    ])
    assert rows[0]["Markets Tab"] == '=HYPERLINK("#gid=11", "Open Markets →")'
    assert rows[0]["Review Tab"] == "—"
    assert rows[1]["Review Tab"] == '=HYPERLINK("#gid=66", "Open Review →")'


def test_split_verified_vs_manual_empty_when_all_clean():
    clean_df = pd.DataFrame([
        {
            "Company Name": "Acme Chem",
            "Website Status": "VERIFIED (HTTP 200)",
            "Email": "sales@acmechem.ng",
            "Phone": "+234 801 234 5678",
            "WhatsApp": "",
            "Buyer Fit / Notes": "Product match listed | Bulk / COA-ready",
        }
    ])
    df_ver, df_man = _split_verified_vs_manual(clean_df)
    assert len(df_ver) == 1
    assert df_man.empty

    mixed_df = pd.concat([
        clean_df,
        pd.DataFrame([
            {
                "Company Name": "Foreign Trader",
                "Website Status": "VERIFIED (HTTP 200)",
                "Email": "x@trader.in",
                "Phone": "+919876543210",
                "WhatsApp": "",
                "Buyer Fit / Notes": "Foreign phone (+91?) — verify HQ",
            }
        ]),
    ], ignore_index=True)
    df_ver2, df_man2 = _split_verified_vs_manual(mixed_df)
    assert len(df_ver2) == 1
    assert len(df_man2) == 1
    assert "Foreign phone" in df_man2.iloc[0]["Issue Reason"]


def test_upsert_buyer_isolates_same_domain_across_hs(temp_db):
    upsert_hs_product(temp_db, "281511", "Caustic Soda")
    upsert_hs_product(temp_db, "2840", "Borax")

    rec_base = {
        "Company Name": "Acme Industrial Chemicals",
        "Country": "Nigeria",
        "Industry Sector": "Bulk Chemical Distributor",
        "Official Website": "https://acmechem.ng/",
        "Website Status": "VERIFIED (HTTP 200)",
        "Email": "sales@acmechem.ng",
        "Phone": "+234 802 111 2222",
    }
    b1, new1 = upsert_buyer_record(temp_db, rec_base, hs_code="281511")
    temp_db.commit()
    b2, new2 = upsert_buyer_record(temp_db, rec_base, hs_code="2840")
    temp_db.commit()

    assert new1 is True
    assert new2 is True
    assert b1.id != b2.id
    all_rows = temp_db.scalars(select(Buyer)).all()
    assert len(all_rows) == 2
    assert {r.hs_code for r in all_rows} == {"281511", "2840"}


def test_build_db_snapshot_strict_hs_isolation(temp_db):
    upsert_hs_product(temp_db, "281511", "Caustic Soda")
    upsert_hs_product(temp_db, "2840", "Borax")

    temp_db.add(MarketTimeseries(
        hs_code="281511",
        country_m49="566",
        country_name="Nigeria",
        period_year="2024",
        import_value_usd=43_000_000,
        india_share_pct=32.8,
        top_suppliers_text="1. India ($14.1M / 32.8%)",
    ))
    upsert_buyer_record(temp_db, {
        "Company Name": "Lagos Chem Ltd",
        "Country": "Nigeria",
        "Official Website": "https://lagoschem.ng/",
        "Website Status": "VERIFIED (HTTP 200)",
        "Email": "info@lagoschem.ng",
    }, hs_code="281511")
    upsert_buyer_record(temp_db, {
        "Company Name": "No Contact Co",
        "Country": "Nigeria",
        "Official Website": "https://nocontact.ng/",
        "Website Status": "VERIFIED (HTTP 200)",
    }, hs_code="281511")
    temp_db.add(AiInsight(
        hs_code="281511",
        product_name="Caustic Soda",
        period="2024",
        executive_summary="Caustic summary",
    ))
    temp_db.add(ResearchRun(
        job_id="run281511",
        hs_code="281511",
        product_name="Caustic Soda",
        period="2024",
        status="completed",
        finished_at=datetime.now(timezone.utc),
    ))
    temp_db.commit()

    # Querying 2840 must NEVER leak 281511 markets, buyers, insights, or run history
    snap_2840 = build_db_snapshot_payload(temp_db, hs_code="2840")
    assert snap_2840 is not None
    assert snap_2840["hs_code"] == "2840"
    assert snap_2840["markets"] == []
    assert snap_2840["buyers"] == []
    assert snap_2840["insights"] is None
    assert snap_2840["history"] == []

    # Querying 281511 returns all its data + accurate denominator on direct_contact_pct
    snap_281511 = build_db_snapshot_payload(temp_db, hs_code="281511")
    assert snap_281511["kpis"]["buyers_count"] == 2
    assert snap_281511["kpis"]["direct_contact_pct"] == 50.0
    assert snap_281511["insights"]["executive_summary"] == "Caustic summary"
    assert len(snap_281511["history"]) == 1

    # Product summary merges presets + DB counts cleanly
    summary = list_products_summary(temp_db)
    s_281511 = next(x for x in summary if x["hs_code"] == "281511")
    s_2840 = next(x for x in summary if x["hs_code"] == "2840")
    assert s_281511["buyers_count"] == 2
    assert s_281511["markets_count"] == 1
    assert s_2840["buyers_count"] == 0


def test_products_api_list_and_update(temp_db, monkeypatch):
    os.environ["ALLOW_OPEN_RUN"] = "true"
    import app.config as cfg
    monkeypatch.setattr(cfg, "ALLOW_OPEN_RUN", True)
    import app.utils as utils
    monkeypatch.setattr(utils, "ALLOW_OPEN_RUN", True)

    from app.main import app

    def _override_db():
        yield temp_db

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        res_get = client.get("/api/products")
        assert res_get.status_code == 200
        codes = {it["hs_code"] for it in res_get.json()["items"]}
        assert {"281511", "2840", "130120"}.issubset(codes)

        res_put = client.put(
            "/api/products/284019",
            json={
                "product_name": "Disodium Tetraborate Decahydrate",
                "sector_terms": "glass, ceramic, detergent",
                "google_sheet_id": "https://docs.google.com/spreadsheets/d/1ABCDEfghij12345/edit#gid=0",
            },
        )
        assert res_put.status_code == 200
        data = res_put.json()
        assert data["google_sheet_id"] == "1ABCDEfghij12345"
        assert data["sector_terms"] == "glass, ceramic, detergent"

        obj = temp_db.get(HsProduct, "284019")
        assert obj is not None
        assert obj.google_sheet_id == "1ABCDEfghij12345"
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_query_planner_uses_custom_sector_terms():
    qs = plan_country_queries(
        country_name="Kenya",
        hs_code="284019",
        product_name="Disodium Tetraborate",
        target_buyers=12,
        custom_sector_terms="glass manufacturing, ceramic tiles",
    )
    joined = " ".join(qs).lower()
    assert "glass manufacturing" in joined
    assert "ceramic tiles" in joined


def test_build_sources_df_includes_hs_code():
    df = build_sources_df("2840", "Borax", ["Kenya", "Egypt"], "2024")
    assert "HS Code" in df.columns
    assert set(df["HS Code"].tolist()) == {"2840"}


def test_enroll_pagination_and_hs_campaign_isolation(temp_db, monkeypatch):
    import app.config as cfg
    import app.utils as utils
    from app.db.outreach_models import EmailCampaign
    from app.main import app
    from app.services.outreach.sequence_engine import (
        enroll_buyers_into_campaign,
        get_campaign_eligibility,
    )

    monkeypatch.setattr(cfg, "ALLOW_OPEN_RUN", True)
    monkeypatch.setattr(utils, "ALLOW_OPEN_RUN", True)

    # Seed 5 clean 281511 buyers + 1 foreign-phone flagged + 1 clean 2840 buyer
    for i in range(5):
        upsert_buyer_record(temp_db, {
            "Company Name": f"Clean Buyer {i}",
            "Country": "Nigeria",
            "Official Website": f"https://cleanbuyer{i}.ng/",
            "Website Status": "VERIFIED (HTTP 200)",
            "Email": f"sales@cleanbuyer{i}.ng",
            "Phone": f"+234 801 000 000{i}",
        }, hs_code="281511")
    upsert_buyer_record(temp_db, {
        "Company Name": "Foreign Trader",
        "Country": "Nigeria",
        "Official Website": "https://foreigntrader.com/",
        "Website Status": "VERIFIED (HTTP 200)",
        "Email": "sales@foreigntrader.com",
        "Phone": "+919876543210",
        "Buyer Fit / Notes": "Foreign phone (+91?) — verify HQ",
    }, hs_code="281511")
    upsert_buyer_record(temp_db, {
        "Company Name": "Borax Glass Co",
        "Country": "Kenya",
        "Official Website": "https://boraxglass.co.ke/",
        "Website Status": "VERIFIED (HTTP 200)",
        "Email": "info@boraxglass.co.ke",
        "Phone": "+254 700 111 222",
    }, hs_code="2840")
    temp_db.commit()

    camp_caustic = EmailCampaign(name="Caustic Batch", hs_code="281511", product_name="Caustic Soda", dry_run=True)
    camp_borax = EmailCampaign(name="Borax Batch", hs_code="2840", product_name="Borax", dry_run=True)
    temp_db.add_all([camp_caustic, camp_borax])
    temp_db.commit()

    elig_before = get_campaign_eligibility(temp_db, camp_caustic)
    assert elig_before["with_email"] == 6
    assert elig_before["eligible_unenrolled"] == 5
    assert elig_before["skipped_counts"]["foreign_phone_flag"] == 1

    # Batch 1: enroll 2 (use_llm=False -> instant templates)
    r1 = enroll_buyers_into_campaign(temp_db, camp_caustic, auto_select_limit=2, use_llm=False)
    assert r1["enrolled"] == 2
    # Batch 2: must grab the NEXT 2 un-enrolled buyers (not loop on batch 1!)
    r2 = enroll_buyers_into_campaign(temp_db, camp_caustic, auto_select_limit=2, use_llm=False)
    assert r2["enrolled"] == 2
    # Batch 3: grabs the 5th clean buyer and stops (foreign phone skipped)
    r3 = enroll_buyers_into_campaign(temp_db, camp_caustic, auto_select_limit=5, use_llm=False)
    assert r3["enrolled"] == 1
    assert r3["skipped_breakdown"].get("foreign_phone_flag") == 1

    def _override_db():
        yield temp_db

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        res_2840 = client.get("/api/outreach/campaigns?hs_code=2840")
        assert res_2840.status_code == 200
        names = [c["name"] for c in res_2840.json()["items"]]
        assert names == ["Borax Batch"]

        res_seq = client.get(f"/api/outreach/campaigns/{camp_caustic.id}/sequences?page=2&limit=2")
        assert res_seq.status_code == 200
        body = res_seq.json()
        assert body["total"] == 5
        assert body["pages"] == 3
        assert len(body["items"]) == 2

        # Header badge summary must isolate per HS code
        sum_caustic = client.get("/api/outreach/summary?hs_code=281511").json()
        sum_borax = client.get("/api/outreach/summary?hs_code=2840").json()
        assert sum_caustic["pending_drafts"] == 5
        assert sum_caustic["unlabeled_buyers"] == 6
        assert sum_borax["pending_drafts"] == 0
        assert sum_borax["unlabeled_buyers"] == 1

        # ML status must scope buyer counts to HS code while reporting global pool size
        ml_caustic = client.get("/api/ml/status?hs_code=281511").json()
        ml_gum = client.get("/api/ml/status?hs_code=130120").json()
        assert ml_caustic["total_buyers"] == 6
        assert ml_caustic["global_total_buyers"] == 7
        assert ml_gum["total_buyers"] == 0
        assert ml_gum["global_total_buyers"] == 7
    finally:
        app.dependency_overrides.pop(get_db, None)
