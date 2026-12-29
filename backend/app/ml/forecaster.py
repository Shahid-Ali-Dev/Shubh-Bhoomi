# backend/app/ml/forecaster.py
import math
from typing import Dict, List, Tuple

import numpy as np
from sklearn.linear_model import Ridge
from sqlalchemy.orm import Session
from statsmodels.tsa.holtwinters import Holt

from app.services.timeseries import load_timeseries_dataframe


def _safe_mape(actual: np.ndarray, pred: np.ndarray) -> float:
    mask = actual > 0
    if not np.any(mask):
        return 0.0
    return float(np.mean(np.abs((actual[mask] - pred[mask]) / actual[mask])) * 100.0)


def _predict_naive(train_y: np.ndarray, steps: int = 1) -> np.ndarray:
    return np.repeat(float(train_y[-1]), steps)


def _predict_ridge_trend(train_x: np.ndarray, train_y: np.ndarray, future_x: np.ndarray) -> np.ndarray:
    model = Ridge(alpha=1.0)
    model.fit(train_x.reshape(-1, 1), train_y)
    preds = model.predict(future_x.reshape(-1, 1))
    return np.maximum(0.0, preds)


def _predict_holt(train_y: np.ndarray, steps: int = 1) -> np.ndarray:
    model = Holt(train_y, damped_trend=True, initialization_method="estimated").fit(optimized=True)
    preds = model.forecast(steps)
    return np.maximum(0.0, np.asarray(preds, dtype=float))


def _rolling_backtest(years: np.ndarray, values: np.ndarray) -> Dict[str, dict]:
    """
    Honest rolling-origin 1-step-ahead backtest comparing Naive vs Ridge Trend vs Damped Holt.
    """
    n = len(values)
    results: Dict[str, Tuple[List[float], List[float]]] = {
        "naive_last_value": ([], []),
        "ridge_linear_trend": ([], []),
    }
    if n >= 5:
        results["holt_damped"] = ([], [])

    start_idx = 2
    for t in range(start_idx, n):
        tr_x, tr_y = years[:t], values[:t]
        actual = float(values[t])

        results["naive_last_value"][0].append(actual)
        results["naive_last_value"][1].append(float(_predict_naive(tr_y, 1)[0]))

        results["ridge_linear_trend"][0].append(actual)
        results["ridge_linear_trend"][1].append(float(_predict_ridge_trend(tr_x, tr_y, np.array([years[t]]))[0]))

        if "holt_damped" in results and t >= 4:
            try:
                p_holt = float(_predict_holt(tr_y, 1)[0])
                results["holt_damped"][0].append(actual)
                results["holt_damped"][1].append(p_holt)
            except Exception:
                pass

    summary: Dict[str, dict] = {}
    for name, (act_list, pred_list) in results.items():
        if not act_list:
            continue
        act = np.asarray(act_list, dtype=float)
        pred = np.asarray(pred_list, dtype=float)
        err = act - pred
        mae = float(np.mean(np.abs(err)))
        rmse = float(math.sqrt(np.mean(err ** 2)))
        mape = _safe_mape(act, pred)
        summary[name] = {
            "n_backtest_points": len(act_list),
            "mae_usd": round(mae),
            "rmse_usd": round(rmse),
            "mape_pct": round(mape, 1),
        }
    return summary


def forecast_country_series(
    country: str,
    years: List[int],
    values: List[float],
    india_shares: List[float],
    horizon: int = 2,
) -> dict:
    paired = sorted(
        [(int(y), float(v), float(s)) for y, v, s in zip(years, values, india_shares) if v > 0],
        key=lambda x: x[0],
    )
    if len(paired) < 3:
        return {
            "country": country,
            "status": "insufficient_history",
            "history_years": len(paired),
            "message": "Need at least 3 annual UN Comtrade observations to backtest and forecast.",
            "history": [
                {"year": str(y), "import_value_usd": round(v), "india_share_pct": round(s, 1)}
                for y, v, s in paired
            ],
            "forecasts": [],
        }

    yr_arr = np.asarray([p[0] for p in paired], dtype=float)
    val_arr = np.asarray([p[1] for p in paired], dtype=float)
    ind_arr = np.asarray([p[2] for p in paired], dtype=float)

    backtest = _rolling_backtest(yr_arr, val_arr)
    best_model = min(backtest.keys(), key=lambda m: backtest[m]["mape_pct"]) if backtest else "ridge_linear_trend"
    best_rmse = float(backtest[best_model]["rmse_usd"]) if best_model in backtest else float(np.std(val_arr) * 0.25)

    last_year = int(yr_arr[-1])
    future_years = np.array([last_year + i for i in range(1, horizon + 1)], dtype=float)

    if best_model == "holt_damped":
        try:
            preds = _predict_holt(val_arr, horizon)
        except Exception:
            best_model = "ridge_linear_trend"
            preds = _predict_ridge_trend(yr_arr, val_arr, future_years)
    elif best_model == "ridge_linear_trend":
        preds = _predict_ridge_trend(yr_arr, val_arr, future_years)
    else:
        preds = _predict_naive(val_arr, horizon)

    # India share momentum slope (pp/year) via Ridge
    ind_model = Ridge(alpha=1.0).fit(yr_arr.reshape(-1, 1), ind_arr)
    ind_slope_pp = round(float(ind_model.coef_[0]), 2)
    ind_preds = np.clip(ind_model.predict(future_years.reshape(-1, 1)), 0.0, 100.0)

    # 80% prediction interval (±1.28 * RMSE * sqrt(step))
    forecasts = []
    last_val = float(val_arr[-1])
    for step_idx, (fy, fval, findia) in enumerate(zip(future_years, preds, ind_preds), start=1):
        margin = 1.28 * max(best_rmse, last_val * 0.06) * math.sqrt(step_idx)
        low = max(0.0, float(fval) - margin)
        high = float(fval) + margin
        yoy = ((float(fval) - last_val) / last_val * 100.0) if last_val > 0 else 0.0
        forecasts.append({
            "year": str(int(fy)),
            "forecast_usd": round(float(fval)),
            "low_80_usd": round(low),
            "high_80_usd": round(high),
            "projected_india_share_pct": round(float(findia), 1),
            "vs_latest_pct": round(yoy, 1),
        })

    return {
        "country": country,
        "status": "ok",
        "history_years": len(paired),
        "selected_model": best_model,
        "india_share_slope_pp_per_yr": ind_slope_pp,
        "backtest": backtest,
        "beats_naive_baseline": (
            best_model != "naive_last_value"
            and "naive_last_value" in backtest
            and backtest[best_model]["mape_pct"] < backtest["naive_last_value"]["mape_pct"]
        ),
        "history": [
            {"year": str(y), "import_value_usd": round(v), "india_share_pct": round(s, 1)}
            for y, v, s in paired
        ],
        "forecasts": forecasts,
    }


def forecast_all_markets(db: Session, hs_code: str = "281511", horizon: int = 2) -> dict:
    df = load_timeseries_dataframe(db, hs_code=hs_code)
    if df.empty:
        return {
            "hs_code": hs_code,
            "status": "no_data",
            "message": "No multi-year trade history in DB yet. Run POST /api/markets/backfill first.",
            "countries": [],
        }

    out = []
    for country, grp in df.groupby("country"):
        out.append(
            forecast_country_series(
                country=str(country),
                years=grp["year"].tolist(),
                values=grp["import_value_usd"].tolist(),
                india_shares=grp["india_share_pct"].tolist(),
                horizon=horizon,
            )
        )

    out.sort(
        key=lambda x: x["forecasts"][0]["forecast_usd"] if x["forecasts"] else 0,
        reverse=True,
    )
    ok_count = sum(1 for x in out if x["status"] == "ok")
    return {
        "hs_code": hs_code,
        "status": "ok" if ok_count else "insufficient_history",
        "horizon_years": horizon,
        "countries_forecasted": ok_count,
        "countries_total": len(out),
        "countries": out,
    }
