# backend/tests/test_milestone1.py
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.db.repository import (  # noqa: E402
    build_db_snapshot_payload,
    compute_run_diff,
    create_or_update_run,
    get_buyer_detail,
    get_buyer_stats,
    query_buyers_paginated,
    upsert_buyers_batch,
)
from app.db.session import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services.dedup import canonical_company_tokens, deduplicate_buyers  # noqa: E402
from app.services.query_planner import plan_country_queries  # noqa: E402
from app.services.search_providers import SearchRouter  # noqa: E402
from app.services.verifier import verify_email_address  # noqa: E402
from app.utils import is_safe_public_url  # noqa: E402


@pytest.fixture()
def test_db():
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


def test_query_planner_scales_with_target():
    small = plan_country_queries("Nigeria", "281511", "Caustic Soda Flakes", target_buyers=3)
    large = plan_country_queries("Nigeria", "281511", "Caustic Soda Flakes", target_buyers=100)
    assert len(small) >= 4
    assert len(large) > len(small) * 4
    assert len(set(large)) == len(large)


def test_dedup_domain_contact_and_fuzzy():
    rows = [
        {
            "Company Name": "Acme Chemicals Ltd.",
            "Country": "Nigeria",
            "Official Website": "https://www.acmechem.ng/",
            "Email": "sales@acmechem.ng",
            "Phone": "+234 801 234 5678",
            "Website Status": "VERIFIED (HTTP 200)",
            "_fit_score": 8,
        },
        {
            "Company Name": "Acme Chemical Nigeria Limited",
            "Country": "Nigeria",
            "Official Website": "https://acmechem.ng/en",
            "Email": "",
            "Phone": "",
            "WhatsApp": "+234 801 234 5678",
            "Website Status": "VERIFIED (HTTP 200)",
            "_fit_score": 6,
        },
        {
            "Company Name": "Delta Industrial Imports",
            "Country": "Nigeria",
            "Official Website": "https://deltaind.ng/",
            "Email": "procurement@deltaind.ng",
            "Phone": "+234 809 999 0000",
            "Website Status": "VERIFIED (HTTP 200)",
            "_fit_score": 9,
        },
        {
            "Company Name": "Delta Industrial Imports Group",
            "Country": "Nigeria",
            "Official Website": "",
            "Email": "procurement@deltaind.ng",
            "Phone": "",
            "Website Status": "Not Found",
            "_fit_score": 2,
        },
        {
            "Company Name": "Kano Soapworks",
            "Country": "Nigeria",
            "Official Website": "https://kanosoap.ng/",
            "Email": "info@kanosoap.ng",
            "Phone": "",
            "Website Status": "VERIFIED (HTTP 200)",
            "_fit_score": 7,
        },
    ]
    deduped, stats = deduplicate_buyers(rows)
    assert stats["output_count"] == 3
    assert stats["merged_total"] == 2
    acme = next(r for r in deduped if "acme" in r["Company Name"].lower())
    assert acme["WhatsApp"] == "+234 801 234 5678"
    assert acme["Email"] == "sales@acmechem.ng"
    assert canonical_company_tokens("Acme Chemicals Ltd.") == "acme"


def test_email_verifier_disposable_and_role_weighting():
    disp = asyncio.run(verify_email_address("sales@mailinator.com", check_mx=False))
    assert disp["is_disposable"] is True
    assert disp["mx_valid"] is False
    assert disp["confidence"] == 0.0

    proc = asyncio.run(verify_email_address("procurement@realchem.co.tz", check_mx=False))
    gmail = asyncio.run(verify_email_address("random@gmail.com", check_mx=False))
    assert proc["confidence"] > gmail["confidence"]
    assert gmail["is_free_webmail"] is True


def test_search_router_failover():
    router = SearchRouter(
        provider_order=["serper", "brave", "ddgs"],
        serper_key="fake-serper",
        brave_key="fake-brave",
    )

    async def fail_serper(_q, _n):
        raise RuntimeError("429 quota exceeded")

    async def ok_brave(_q, _n):
        return [{"title": "Buyer Co", "url": "https://buyerco.ng", "snippet": "Caustic soda"}]

    router._query_serper = fail_serper
    router._query_brave = ok_brave

    hits, counts = asyncio.run(router.search_many(["nigeria caustic soda"]))
    assert len(hits) == 1
    assert hits[0]["url"] == "https://buyerco.ng"
    assert counts.get("brave") == 1


def test_db_upsert_pagination_and_run_diff(test_db):
    create_or_update_run(
        test_db, "run1", "281511", "Caustic Soda Flakes", "2024", "focus_markets", ["Nigeria"], 5
    )
    rows_r1 = [
        {
            "Company Name": "Alpha Chem Ltd",
            "Country": "Nigeria",
            "Industry Sector": "Soap",
            "Official Website": "https://alphachem.ng/",
            "Website Status": "VERIFIED (HTTP 200)",
            "Email": "info@alphachem.ng",
            "Phone": "+234 801 111 1111",
            "_fit_score": 8,
            "_mx_results": {"info@alphachem.ng": {"mx_valid": True, "mx_hosts": ["mx.alphachem.ng"], "confidence": 0.82}},
        },
        {
            "Company Name": "Beta Oils Ltd",
            "Country": "Tanzania",
            "Industry Sector": "Edible Oil",
            "Official Website": "https://betaoils.co.tz/",
            "Website Status": "VERIFIED (HTTP 200)",
            "Email": "procurement@betaoils.co.tz",
            "Phone": "+255 712 222 222",
            "_fit_score": 10,
        },
    ]
    total_saved, new_cnt = upsert_buyers_batch(test_db, rows_r1, hs_code="281511", job_id="run1")
    assert (total_saved, new_cnt) == (2, 2)

    from app.db.repository import update_run_state
    update_run_state(test_db, "run1", status="completed")

    # Second run updates Alpha email and adds Gamma
    create_or_update_run(
        test_db, "run2", "281511", "Caustic Soda Flakes", "2024", "focus_markets", ["Nigeria"], 5
    )
    rows_r2 = [
        {
            "Company Name": "Alpha Chem Ltd",
            "Country": "Nigeria",
            "Official Website": "https://alphachem.ng/",
            "Website Status": "VERIFIED (HTTP 200)",
            "Email": "procurement@alphachem.ng",
            "_fit_score": 9,
        },
        {
            "Company Name": "Gamma Waterworks",
            "Country": "Kenya",
            "Official Website": "https://gammawater.co.ke/",
            "Website Status": "VERIFIED (HTTP 200)",
            "Email": "",
            "_fit_score": 6,
        },
    ]
    _, new_r2 = upsert_buyers_batch(test_db, rows_r2, hs_code="281511", job_id="run2")
    assert new_r2 == 1

    # Verify pagination & filtering
    page = query_buyers_paginated(test_db, page=1, limit=1, sort_by="fit_score_rule", sort_dir="desc")
    assert page["total"] == 3
    assert page["pages"] == 3
    assert page["items"][0]["company_name"] == "Beta Oils Ltd"

    filtered = query_buyers_paginated(test_db, has_email=True, country="Nigeria")
    assert filtered["total"] == 1
    assert filtered["items"][0]["email"] == "procurement@alphachem.ng"

    # Detail keeps both historical emails in buyer_contacts
    alpha_id = filtered["items"][0]["id"]
    detail = get_buyer_detail(test_db, alpha_id)
    emails_in_db = {c["value"] for c in detail["contacts"] if c["type"] == "email"}
    assert {"info@alphachem.ng", "procurement@alphachem.ng"}.issubset(emails_in_db)

    # Stats & run diff
    stats = get_buyer_stats(test_db)
    assert stats["total_buyers"] == 3
    assert stats["mx_valid_emails"] == 1

    diff = compute_run_diff(test_db, "run2")
    assert diff["compared_with_job_id"] == "run1"
    assert diff["new_buyers_count"] == 1
    assert diff["email_changes_count"] == 1

    # Snapshot compatibility
    snap = build_db_snapshot_payload(test_db)
    assert snap is not None
    assert snap["kpis"]["buyers_count"] == 3


def test_api_endpoints_integration(test_db):
    def override_get_db():
        try:
            yield test_db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    try:
        upsert_buyers_batch(
            test_db,
            [
                {
                    "Company Name": "Zed Chem",
                    "Country": "South Africa",
                    "Official Website": "https://zedchem.co.za/",
                    "Website Status": "VERIFIED (HTTP 200)",
                    "Email": "sales@zedchem.co.za",
                    "_fit_score": 9,
                }
            ],
            hs_code="281511",
        )
        client = TestClient(app)

        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        assert r_health.json()["version"] == "2.0.0"

        r_buyers = client.get("/api/buyers?limit=10&country=South Africa")
        assert r_buyers.status_code == 200
        data = r_buyers.json()
        assert data["total"] == 1
        assert data["items"][0]["company_name"] == "Zed Chem"

        r_stats = client.get("/api/buyers/stats")
        assert r_stats.status_code == 200
        assert r_stats.json()["total_buyers"] == 1

        r_csv = client.get("/api/export/csv")
        assert r_csv.status_code == 200
        assert "Zed Chem" in r_csv.text
    finally:
        app.dependency_overrides.clear()


def test_ssrf_guard_blocks_private_addresses():
    assert is_safe_public_url("http://127.0.0.1:8000/") is False
    assert is_safe_public_url("http://localhost/admin") is False
    assert is_safe_public_url("http://169.254.169.254/latest/meta-data/") is False
    assert is_safe_public_url("file:///etc/passwd") is False
