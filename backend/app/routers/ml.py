# backend/app/routers/ml.py
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Buyer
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
def ml_status(db: Session = Depends(get_db)):
    total_buyers = int(db.scalar(select(func.count(Buyer.id))) or 0)
    human_labeled = int(
        db.scalar(select(func.count(Buyer.id)).where(Buyer.human_label.is_not(None))) or 0
    )
    ml_scored = int(
        db.scalar(select(func.count(Buyer.id)).where(Buyer.ml_fit_prob.is_not(None))) or 0
    )
    reg = load_ml_metrics()
    return {
        "total_buyers": total_buyers,
        "human_labeled_count": human_labeled,
        "ml_scored_count": ml_scored,
        "human_label_threshold": 40,
        **reg,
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
