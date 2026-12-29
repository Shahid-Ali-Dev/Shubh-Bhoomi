# backend/tests/test_milestone2.py
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.db.models import MarketTimeseries  # noqa: E402
from app.db.repository import upsert_buyers_batch  # noqa: E402
from app.db.session import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.ml.clustering import cluster_buyers  # noqa: E402
from app.ml.forecaster import forecast_all_markets, forecast_country_series  # noqa: E402
from app.ml.lead_scorer import train_lead_scorer  # noqa: E402
from app.services.timeseries import (  # noqa: E402
    compute_market_opportunity_metrics,
    get_market_timeseries_summary,
)


@pytest.fixture()
def ml_db():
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


def _seed_buyers(db, count: int = 32):
    rows = []
    for i in range(count):
        good = i % 2 == 0
        country = ["Nigeria", "Tanzania", "South Africa", "Kenya"][i % 4]
        sector = (
            "Soap & Detergent Manufacturer" if i % 3 == 0
            else "Edible Oil Refinery" if i % 3 == 1
            else "Industrial Chemical Distributor"
        )
        rows.append({
            "Company Name": f"TestBuyer {i} Co",
            "Country": country,
            "Industry Sector": sector,
            "Official Website": f"https://buyer{i}.co.ng/" if good else "",
            "Website Status": "VERIFIED (HTTP 200)" if good else "Not Found / Check Manually",
            "Email": f"procurement@buyer{i}.co.ng" if good else "",
            "Phone": "+234 801 234 5678" if good else "",
            "WhatsApp": "+234 801 234 5678" if (good and i % 4 == 0) else "",
            "Contact Page": f"https://buyer{i}.co.ng/contact" if good else "",
            "Buyer Fit / Notes": (
                "MX-verified email | Product match listed | Bulk / COA-ready"
                if good
                else "Small-pack / DIY cues — verify MOQ"
            ),
            "_fit_score": 10 if good else -2,
            "_mx_results": (
                {f"procurement@buyer{i}.co.ng": {"mx_valid": True, "mx_hosts": ["mx.test"], "confidence": 0.96}}
                if good
                else {}
            ),
        })
    upsert_buyers_batch(db, rows, hs_code="281511")


def _seed_timeseries(db):
    data = [
        ("Nigeria", "566", [2019, 2020, 2021, 2022, 2023, 2024], [30e6, 33e6, 36e6, 40e6, 42e6, 45e6], [42, 44, 46, 49, 51, 53]),
        ("Tanzania", "834", [2019, 2020, 2021, 2022, 2023, 2024], [8e6, 9e6, 10.5e6, 11e6, 12.2e6, 13.5e6], [62, 65, 67, 68, 70, 71]),
    ]
    for country, m49, years, vals, shares in data:
        for y, v, s in zip(years, vals, shares):
            db.add(
                MarketTimeseries(
                    hs_code="281511",
                    country_m49=m49,
                    country_name=country,
                    period_year=str(y),
                    flow_code="M",
                    import_value_usd=v,
                    india_share_pct=s,
                )
            )
    db.commit()


def test_opportunity_metrics_computation():
    series = [
        {"period_year": "2021", "import_value_usd": 10_000_000, "india_share_pct": 50},
        {"period_year": "2022", "import_value_usd": 12_000_000, "india_share_pct": 52},
        {"period_year": "2023", "import_value_usd": 15_000_000, "india_share_pct": 55},
        {"period_year": "2024", "import_value_usd": 18_000_000, "india_share_pct": 60},
    ]
    m = compute_market_opportunity_metrics(series)
    assert m["latest_year"] == "2024"
    assert m["yoy_growth_pct"] == 20.0
    assert m["india_share_delta_pp"] == 5.0
    assert m["cagr_3y_pct"] is not None and m["cagr_3y_pct"] > 20.0
    assert 0 <= m["opportunity_index"] <= 100


def test_lead_scorer_trains_evaluates_and_explains(ml_db, tmp_path, monkeypatch):
    import app.ml.registry as reg

    monkeypatch.setattr(reg, "ML_ARTIFACTS_DIR", tmp_path)
    monkeypatch.setattr(reg, "LEAD_MODEL_PATH", tmp_path / "lead_scorer.joblib")
    monkeypatch.setattr(reg, "LEAD_METRICS_PATH", tmp_path / "lead_scorer_metrics.json")

    _seed_buyers(ml_db, count=32)
    _seed_timeseries(ml_db)

    res = train_lead_scorer(ml_db, score_after_train=True)
    assert res["status"] == "trained"
    assert res["buyers_scored"] == 32
    assert res["label_source"] == "weak_supervision"
    assert len(res["model_comparison"]) == 3
    assert res["best_metrics"]["roc_auc"] > 0.9

    from app.db.models import Buyer
    from sqlalchemy import select
    scored = ml_db.scalars(select(Buyer).where(Buyer.ml_fit_prob.is_not(None))).all()
    assert len(scored) == 32
    assert any(b.ml_tier == "A" for b in scored)
    assert any(b.ml_explanation_json and "top_positive" in b.ml_explanation_json for b in scored)


def test_forecaster_backtest_and_insufficient_history_guard():
    res_short = forecast_country_series("Ghana", [2023, 2024], [5e6, 6e6], [20, 22])
    assert res_short["status"] == "insufficient_history"

    res_ok = forecast_country_series(
        "Nigeria",
        [2019, 2020, 2021, 2022, 2023, 2024],
        [30e6, 33e6, 36e6, 40e6, 42e6, 45e6],
        [42, 44, 46, 49, 51, 53],
        horizon=2,
    )
    assert res_ok["status"] == "ok"
    assert len(res_ok["forecasts"]) == 2
    assert res_ok["india_share_slope_pp_per_yr"] > 0
    for fc in res_ok["forecasts"]:
        assert fc["low_80_usd"] <= fc["forecast_usd"] <= fc["high_80_usd"]


def test_clustering_auto_k_and_silhouette(ml_db, tmp_path, monkeypatch):
    import app.ml.registry as reg

    monkeypatch.setattr(reg, "ML_ARTIFACTS_DIR", tmp_path)
    monkeypatch.setattr(reg, "CLUSTER_REPORT_PATH", tmp_path / "clusters_report.json")

    _seed_buyers(ml_db, count=18)
    rep = cluster_buyers(ml_db, hs_code="281511")
    assert rep["status"] == "ok"
    assert 2 <= rep["n_clusters"] <= 6
    assert sum(c["count"] for c in rep["clusters"]) == 18


def test_ml_and_markets_api_endpoints(ml_db, tmp_path, monkeypatch):
    import app.ml.registry as reg

    monkeypatch.setattr(reg, "ML_ARTIFACTS_DIR", tmp_path)
    monkeypatch.setattr(reg, "LEAD_MODEL_PATH", tmp_path / "lead_scorer.joblib")
    monkeypatch.setattr(reg, "LEAD_METRICS_PATH", tmp_path / "lead_scorer_metrics.json")
    monkeypatch.setattr(reg, "CLUSTER_REPORT_PATH", tmp_path / "clusters_report.json")

    _seed_buyers(ml_db, count=24)
    _seed_timeseries(ml_db)

    def override_get_db():
        try:
            yield ml_db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)

        r_ts = client.get("/api/markets/timeseries?hs_code=281511")
        assert r_ts.status_code == 200
        assert r_ts.json()["countries_count"] == 2

        r_fc = client.get("/api/markets/forecast?hs_code=281511")
        assert r_fc.status_code == 200
        assert r_fc.json()["countries_forecasted"] == 2

        r_st = client.get("/api/ml/status")
        assert r_st.status_code == 200
        assert r_st.json()["total_buyers"] == 24

        r_cl = client.get("/api/ml/clusters?hs_code=281511")
        assert r_cl.status_code == 200
        assert r_cl.json()["status"] == "ok"

        # Ensure summary matches forecast helper
        assert get_market_timeseries_summary(ml_db, "281511")["years"] == ["2019", "2020", "2021", "2022", "2023", "2024"]
        assert forecast_all_markets(ml_db, "281511")["status"] == "ok"
    finally:
        app.dependency_overrides.clear()
