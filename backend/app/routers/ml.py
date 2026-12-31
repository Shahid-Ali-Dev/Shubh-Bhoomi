# backend/app/routers/ml.py
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Buyer
from app.db.repository import serialize_buyer
from app.db.session import get_db
from app.ml.clustering import cluster_buyers
from app.ml.forecaster import forecast_all_markets
from app.ml.lead_scorer import score_buyers_in_db, train_lead_scorer
from app.ml.registry import load_ml_metrics
from app.services.timeseries import (
    DEFAULT_HISTORY_YEARS,
    backfill_market_timeseries,
    get_market_timeseries_summary,
)
from app.utils import verify_demo_passcode

router = APIRouter(prefix="/api", tags=["Markets & ML"])


class BackfillRequest(BaseModel):
    hs_code: str = Field(default="281511", pattern=r"^\d{4,6}$")
    product_name: str = Field(default="")
    years: List[str] = Field(default_factory=lambda: list(DEFAULT_HISTORY_YEARS))
    selection_mode: str = Field(default="focus_markets")
    top_n_countries: int = Field(default=5, ge=1, le=15)
    force_refresh: bool = False


class TrainMLRequest(BaseModel):
    hs_code: str = Field(default="", description="Optional HS code filter; blank trains across all HS codes.")
    score_after_train: bool = True


class SimulateLeadRequest(BaseModel):
    verified_site: bool = True
    has_email: bool = True
    mx_valid: bool = True
    has_whatsapp: bool = False
    has_phone: bool = True
    has_contact_page: bool = True
    product_match: bool = True
    bulk_coa_ready: bool = True
    local_tld: bool = True
    foreign_phone: bool = False
    small_pack_cue: bool = False
    is_distributor_or_refinery: bool = True


@router.get("/markets/timeseries")
def market_timeseries(
    hs_code: str = Query(default="281511"),
    db: Session = Depends(get_db),
):
    return get_market_timeseries_summary(db, hs_code=hs_code)


@router.post("/markets/backfill")
def trigger_timeseries_backfill(
    req: BackfillRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    return backfill_market_timeseries(
        db=db,
        hs_code=req.hs_code,
        product_name=req.product_name,
        years=req.years,
        selection_mode=req.selection_mode,
        top_n_countries=req.top_n_countries,
        force_refresh=req.force_refresh,
    )


@router.get("/markets/forecast")
def market_demand_forecast(
    hs_code: str = Query(default="281511"),
    horizon: int = Query(default=2, ge=1, le=3),
    db: Session = Depends(get_db),
):
    return forecast_all_markets(db, hs_code=hs_code, horizon=horizon)


@router.get("/ml/status")
def ml_status(
    hs_code: str = Query(default="", description="Optional HS code scope for buyer counts (model metrics remain global)."),
    db: Session = Depends(get_db),
):
    code = hs_code.strip()
    global_total = int(db.scalar(select(func.count(Buyer.id))) or 0)
    global_labeled = int(
        db.scalar(select(func.count(Buyer.id)).where(Buyer.human_label.is_not(None))) or 0
    )
    global_scored = int(
        db.scalar(select(func.count(Buyer.id)).where(Buyer.ml_fit_prob.is_not(None))) or 0
    )

    if code:
        total_buyers = int(
            db.scalar(select(func.count(Buyer.id)).where(Buyer.hs_code == code)) or 0
        )
        human_labeled = int(
            db.scalar(select(func.count(Buyer.id)).where(Buyer.hs_code == code, Buyer.human_label.is_not(None))) or 0
        )
        ml_scored = int(
            db.scalar(select(func.count(Buyer.id)).where(Buyer.hs_code == code, Buyer.ml_fit_prob.is_not(None))) or 0
        )
    else:
        total_buyers = global_total
        human_labeled = global_labeled
        ml_scored = global_scored

    reg = load_ml_metrics()
    return {
        "scope_hs_code": code,
        "total_buyers": total_buyers,
        "human_labeled_count": human_labeled,
        "ml_scored_count": ml_scored,
        "global_total_buyers": global_total,
        "global_human_labeled_count": global_labeled,
        "global_ml_scored_count": global_scored,
        "human_label_threshold": 40,
        **reg,
    }


@router.get("/ml/distribution")
def ml_distribution_and_queue(
    hs_code: str = Query(default=""),
    queue_limit: int = Query(default=12, ge=1, le=40),
    db: Session = Depends(get_db),
):
    """Returns probability histogram, Tier A/B/C/D counts, and most-uncertain unlabeled queue."""
    stmt = select(Buyer)
    if hs_code.strip():
        stmt = stmt.where(Buyer.hs_code == hs_code.strip())
    buyers = db.scalars(stmt).all()

    bins = [
        {"range": "0–20%", "min": 0.0, "max": 0.2, "count": 0},
        {"range": "20–40%", "min": 0.2, "max": 0.4, "count": 0},
        {"range": "40–60%", "min": 0.4, "max": 0.6, "count": 0},
        {"range": "60–80%", "min": 0.6, "max": 0.8, "count": 0},
        {"range": "80–100%", "min": 0.8, "max": 1.01, "count": 0},
    ]
    tiers = {"A": 0, "B": 0, "C": 0, "D": 0, "unscored": 0}
    unlabeled = []

    for b in buyers:
        if b.ml_fit_prob is None:
            tiers["unscored"] += 1
        else:
            p = float(b.ml_fit_prob)
            for bn in bins:
                if bn["min"] <= p < bn["max"]:
                    bn["count"] += 1
                    break
            t = (b.ml_tier or "D").upper()
            tiers[t] = tiers.get(t, 0) + 1

        if not b.human_label:
            # Prioritize leads closest to decision boundary (0.5) for active learning
            prob = float(b.ml_fit_prob) if b.ml_fit_prob is not None else min(1.0, max(0.0, float(b.fit_score_rule or 50) / 100.0))
            uncertainty = 1.0 - abs(prob - 0.5) * 2.0
            unlabeled.append((uncertainty, b))

    unlabeled.sort(key=lambda x: x[0], reverse=True)
    queue = []
    for unc, b in unlabeled[:queue_limit]:
        item = serialize_buyer(b)
        item["uncertainty_score"] = round(unc, 3)
        queue.append(item)

    return {
        "total_buyers": len(buyers),
        "histogram": [{"range": x["range"], "count": x["count"]} for x in bins],
        "tiers": tiers,
        "active_learning_queue": queue,
    }


@router.post("/ml/simulate")
def simulate_lead_score(req: SimulateLeadRequest):
    """Interactive what-if lead scorer reflecting the domain signals used by the ML pipeline."""
    factors = []
    logit = -0.35

    def add(cond: bool, pos_w: float, neg_w: float, label: str):
        nonlocal logit
        w = pos_w if cond else neg_w
        logit += w
        if abs(w) > 0:
            factors.append({"label": label, "impact": round(w, 2), "active": cond})

    add(req.verified_site, 0.55, -0.45, "HTTP-200 verified site")
    add(req.has_email, 0.65, -0.60, "Direct email discovered")
    add(req.mx_valid and req.has_email, 0.45, -0.30 if req.has_email else 0.0, "Valid DNS MX record")
    add(req.has_whatsapp, 0.40, 0.0, "Direct WhatsApp available")
    add(req.has_phone, 0.20, -0.10, "Phone number listed")
    add(req.has_contact_page, 0.20, -0.10, "Verified contact page")
    add(req.product_match, 0.70, -0.35, "Exact product match on site")
    add(req.bulk_coa_ready, 0.50, -0.15, "Bulk / COA-ready cues")
    add(req.local_tld, 0.35, -0.10, "Target-country local TLD")
    add(req.is_distributor_or_refinery, 0.35, -0.20, "Distributor / refinery sector")
    add(req.foreign_phone, -0.95, 0.0, "Foreign phone HQ mismatch")
    add(req.small_pack_cue, -0.45, 0.0, "Small-pack / retail MOQ cue")

    import math
    prob = 1.0 / (1.0 + math.exp(-logit))
    tier = "A" if prob >= 0.78 else ("B" if prob >= 0.58 else ("C" if prob >= 0.38 else "D"))
    factors.sort(key=lambda x: abs(x["impact"]), reverse=True)
    return {
        "probability": round(prob, 4),
        "percent": round(prob * 100),
        "tier": tier,
        "note": "Interactive heuristic preview aligned with backend lead_scorer.py features.",
        "factors": factors,
    }


@router.post("/ml/train")
def train_ml_models(
    req: TrainMLRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    return train_lead_scorer(db, hs_code=req.hs_code, score_after_train=req.score_after_train)


@router.post("/ml/score")
def score_buyers(
    hs_code: str = Query(default=""),
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    return score_buyers_in_db(db, hs_code=hs_code)


@router.get("/ml/clusters")
def buyer_sector_clusters(
    hs_code: str = Query(default=""),
    n_clusters: Optional[int] = Query(default=None, ge=2, le=6),
    db: Session = Depends(get_db),
):
    return cluster_buyers(db, hs_code=hs_code, n_clusters=n_clusters)
