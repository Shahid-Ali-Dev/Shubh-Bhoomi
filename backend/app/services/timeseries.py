# backend/app/services/timeseries.py
import math
from typing import Callable, Dict, List, Optional

import pandas as pd
from sqlalchemy import asc, select
from sqlalchemy.orm import Session

from app.config import DEFAULT_FOCUS_ORDER, get_hs_preset
from app.db.models import MarketTimeseries
from app.db.repository import upsert_market_rows
from app.services.comtrade import load_or_fetch_markets

DEFAULT_HISTORY_YEARS = ["2019", "2020", "2021", "2022", "2023", "2024"]


def backfill_market_timeseries(
    db: Session,
    hs_code: str = "281511",
    product_name: str = "",
    years: Optional[List[str]] = None,
    selection_mode: str = "focus_markets",
    top_n_countries: int = 5,
    force_refresh: bool = False,
    log_fn: Callable[[str], None] = print,
) -> dict:
    """
    Backfills multi-year UN Comtrade annual import panels into `market_timeseries`.
    Skips years already populated in DB unless `force_refresh=True`.
    """
    preset = get_hs_preset(hs_code, product_name)
    target_years = sorted(set(str(y) for y in (years or DEFAULT_HISTORY_YEARS)))
    years_fetched: List[str] = []
    years_skipped: List[str] = []
    total_rows_upserted = 0

    for yr in target_years:
        if not force_refresh:
            existing_cnt = len(
                db.scalars(
                    select(MarketTimeseries.id).where(
                        MarketTimeseries.hs_code == hs_code,
                        MarketTimeseries.period_year == yr,
                    )
                ).all()
            )
            if existing_cnt >= top_n_countries:
                years_skipped.append(yr)
                log_fn(f"[TS] Skipping {hs_code}/{yr} (already {existing_cnt} market(s) in DB).")
                continue

        df_yr = load_or_fetch_markets(
            hs_code=hs_code,
            product_name=preset["product_name"],
            period=yr,
            selection_mode=selection_mode,
            top_n_countries=top_n_countries,
            force_refresh=force_refresh,
            log_fn=log_fn,
        )
        if not df_yr.empty:
            saved = upsert_market_rows(db, hs_code=hs_code, period=yr, df_markets=df_yr)
            total_rows_upserted += len(saved)
            years_fetched.append(yr)

    return {
        "hs_code": hs_code,
        "years_requested": target_years,
        "years_fetched": years_fetched,
        "years_skipped": years_skipped,
        "rows_upserted": total_rows_upserted,
    }


def compute_market_opportunity_metrics(series: List[dict]) -> dict:
    """
    Computes YoY growth, 3-year CAGR, India supplier-share momentum, CV volatility,
    and a transparent Market Opportunity Index (0-100) from sorted yearly records.
    """
    valid = [r for r in series if float(r.get("import_value_usd") or 0) > 0]
    if not valid:
        return {
            "latest_year": None,
            "latest_value_usd": 0.0,
            "latest_india_share_pct": 0.0,
            "yoy_growth_pct": None,
            "cagr_3y_pct": None,
            "india_share_delta_pp": None,
            "volatility_cv": None,
            "opportunity_index": 0.0,
        }

    valid.sort(key=lambda x: int(x["period_year"]))
    latest = valid[-1]
    latest_val = float(latest["import_value_usd"])
    latest_india = float(latest.get("india_share_pct") or 0.0)

    yoy = None
    india_delta = None
    if len(valid) >= 2:
        prev = valid[-2]
        prev_val = float(prev["import_value_usd"])
        if prev_val > 0:
            yoy = round(((latest_val - prev_val) / prev_val) * 100.0, 1)
        india_delta = round(latest_india - float(prev.get("india_share_pct") or 0.0), 1)

    cagr_3y = None
    if len(valid) >= 4:
        base = valid[-4]
        span = int(latest["period_year"]) - int(base["period_year"])
        base_val = float(base["import_value_usd"])
        if span > 0 and base_val > 0:
            cagr_3y = round(((latest_val / base_val) ** (1.0 / span) - 1.0) * 100.0, 1)
    elif len(valid) >= 2:
        base = valid[0]
        span = int(latest["period_year"]) - int(base["period_year"])
        base_val = float(base["import_value_usd"])
        if span > 0 and base_val > 0:
            cagr_3y = round(((latest_val / base_val) ** (1.0 / span) - 1.0) * 100.0, 1)

    vals = [float(r["import_value_usd"]) for r in valid]
    mean_v = sum(vals) / len(vals)
    vol_cv = None
    if len(vals) >= 2 and mean_v > 0:
        var = sum((v - mean_v) ** 2 for v in vals) / (len(vals) - 1)
        vol_cv = round(math.sqrt(var) / mean_v, 3)

    # Transparent weighted Opportunity Index (0-100):
    # 40% log market size + 30% India share + 20% growth momentum + 10% stability
    size_score = min(1.0, math.log10(max(latest_val, 1.0)) / 8.0)  # ~$100M -> 1.0
    india_score = min(1.0, latest_india / 80.0)
    growth_ref = cagr_3y if cagr_3y is not None else (yoy if yoy is not None else 0.0)
    growth_score = max(0.0, min(1.0, (growth_ref + 20.0) / 50.0))
    stability_score = max(0.0, 1.0 - min(1.0, (vol_cv or 0.2)))

    opp_index = round(
        (0.40 * size_score + 0.30 * india_score + 0.20 * growth_score + 0.10 * stability_score) * 100.0,
        1,
    )

    return {
        "latest_year": str(latest["period_year"]),
        "latest_value_usd": round(latest_val),
        "latest_india_share_pct": round(latest_india, 1),
        "yoy_growth_pct": yoy,
        "cagr_3y_pct": cagr_3y,
        "india_share_delta_pp": india_delta,
        "volatility_cv": vol_cv,
        "opportunity_index": opp_index,
    }


def get_market_timeseries_summary(db: Session, hs_code: str = "281511") -> dict:
    """Returns grouped multi-year trade history + computed opportunity metrics for an HS code."""
    rows = db.scalars(
        select(MarketTimeseries)
        .where(MarketTimeseries.hs_code == hs_code)
        .order_by(asc(MarketTimeseries.country_name), asc(MarketTimeseries.period_year))
    ).all()

    by_country: Dict[str, List[dict]] = {}
    years_set = set()
    for r in rows:
        years_set.add(str(r.period_year))
        by_country.setdefault(r.country_name, []).append({
            "country_m49": r.country_m49,
            "period_year": str(r.period_year),
            "import_value_usd": round(float(r.import_value_usd)),
            "india_share_pct": round(float(r.india_share_pct), 1),
            "top_suppliers": r.top_suppliers_json or [],
            "end_use": r.end_use,
            "market_fit": r.market_fit,
        })

    countries_out = []
    for c_name, series in by_country.items():
        metrics = compute_market_opportunity_metrics(series)
        countries_out.append({
            "country": c_name,
            "is_focus_market": c_name in DEFAULT_FOCUS_ORDER,
            "years_count": len(series),
            "series": series,
            "metrics": metrics,
        })

    countries_out.sort(key=lambda x: x["metrics"]["opportunity_index"], reverse=True)
    return {
        "hs_code": hs_code,
        "years": sorted(years_set),
        "countries_count": len(countries_out),
        "countries": countries_out,
    }


def load_timeseries_dataframe(db: Session, hs_code: str = "281511") -> pd.DataFrame:
    rows = db.scalars(
        select(MarketTimeseries)
        .where(MarketTimeseries.hs_code == hs_code)
        .order_by(asc(MarketTimeseries.country_name), asc(MarketTimeseries.period_year))
    ).all()
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame([
        {
            "hs_code": r.hs_code,
            "country_m49": r.country_m49,
            "country": r.country_name,
            "year": int(r.period_year),
            "import_value_usd": float(r.import_value_usd),
            "india_share_pct": float(r.india_share_pct),
        }
        for r in rows
    ])
