# backend/app/ml/lead_scorer.py
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, f1_score, roc_auc_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.db.models import Buyer, MarketTimeseries
from app.ml.features import (
    FEATURE_DESCRIPTIONS,
    FEATURE_NAMES,
    build_feature_matrix,
    derive_weak_supervision_label,
    extract_buyer_feature_row,
)
from app.ml.registry import load_lead_model_bundle, save_lead_model_bundle

MIN_ROWS_FOR_TRAINING = 20


def _build_market_lookup(db: Session) -> Dict[str, Tuple[float, float]]:
    rows = db.scalars(
        select(MarketTimeseries).order_by(desc(MarketTimeseries.period_year))
    ).all()
    lookup: Dict[str, Tuple[float, float]] = {}
    for r in rows:
        if r.country_name not in lookup:
            lookup[r.country_name] = (float(r.import_value_usd or 0.0), float(r.india_share_pct or 0.0))
    return lookup


def _prob_to_tier(prob: float) -> str:
    if prob >= 0.78:
        return "A"
    if prob >= 0.55:
        return "B"
    if prob >= 0.35:
        return "C"
    return "D"


def _precision_at_k(y_true: np.ndarray, y_prob: np.ndarray, k: int = 20) -> float:
    if len(y_true) == 0:
        return 0.0
    k_eff = min(k, len(y_true))
    top_idx = np.argsort(-y_prob)[:k_eff]
    return float(np.mean(y_true[top_idx]))


def _extract_global_importances(model_name: str, estimator: Pipeline | Any) -> List[dict]:
    raw_imp: Optional[np.ndarray] = None
    if model_name == "logistic_regression" and isinstance(estimator, Pipeline):
        clf = estimator.named_steps["clf"]
        raw_imp = np.abs(clf.coef_[0])
    elif hasattr(estimator, "feature_importances_"):
        raw_imp = np.asarray(estimator.feature_importances_, dtype=float)

    if raw_imp is None or len(raw_imp) != len(FEATURE_NAMES):
        return []

    total = float(np.sum(raw_imp)) or 1.0
    items = [
        {
            "feature": name,
            "description": FEATURE_DESCRIPTIONS.get(name, name),
            "importance": round(float(val / total), 4),
        }
        for name, val in zip(FEATURE_NAMES, raw_imp)
    ]
    items.sort(key=lambda x: x["importance"], reverse=True)
    return items[:12]


def _explain_single_row(
    model_name: str,
    estimator: Any,
    x_df: pd.DataFrame,
    row_idx: int,
    base_prob: float,
    global_importances: List[dict],
) -> dict:
    """Computes human-readable top positive and negative drivers for a single buyer score."""
    row_vals = x_df.iloc[row_idx].to_dict()
    contribs: List[Tuple[str, float]] = []

    if model_name == "logistic_regression" and isinstance(estimator, Pipeline):
        scaler = estimator.named_steps["scaler"]
        clf = estimator.named_steps["clf"]
        z = scaler.transform(x_df.iloc[[row_idx]])[0]
        raw_c = z * clf.coef_[0]
        contribs = list(zip(FEATURE_NAMES, raw_c.tolist()))
    else:
        # Lightweight local attribution weighted by top global importances vs active feature
        imp_map = {item["feature"]: item["importance"] for item in global_importances}
        for f_name, f_val in row_vals.items():
            w = imp_map.get(f_name, 0.0)
            if w <= 0:
                continue
            negative_feature = any(
                tag in f_name for tag in ("unreachable", "invalid", "foreign", "diy", "regional", "free_webmail", "third_party")
            )
            if f_val > 0:
                contribs.append((f_name, -w if negative_feature else w))

    pos = sorted([(f, v) for f, v in contribs if v > 0.01], key=lambda x: x[1], reverse=True)[:3]
    neg = sorted([(f, v) for f, v in contribs if v < -0.01], key=lambda x: x[1])[:3]

    return {
        "model": model_name,
        "probability": round(base_prob, 4),
        "tier": _prob_to_tier(base_prob),
        "top_positive": [
            {"feature": f, "label": FEATURE_DESCRIPTIONS.get(f, f), "impact": round(float(v), 3)}
            for f, v in pos
        ],
        "top_negative": [
            {"feature": f, "label": FEATURE_DESCRIPTIONS.get(f, f), "impact": round(float(v), 3)}
            for f, v in neg
        ],
    }


def _collect_training_data(
    buyers: List[Buyer],
    market_lookup: Dict[str, Tuple[float, float]],
) -> Tuple[pd.DataFrame, np.ndarray, str, int]:
    """
    Returns (X, y, label_source, human_count).
    Uses human labels exclusively when >= 40 human labels exist with both classes;
    otherwise clearly flags 'hybrid' or 'weak_supervision'.
    """
    X_all = build_feature_matrix(buyers, market_lookup)
    human_indices: List[int] = []
    human_y: List[int] = []
    weak_y: List[int] = []

    for i, b in enumerate(buyers):
        feat_row = X_all.iloc[i].to_dict()
        weak_y.append(derive_weak_supervision_label(b, feat_row))
        if b.human_label in ("qualified", "disqualified", "duplicate"):
            human_indices.append(i)
            human_y.append(1 if b.human_label == "qualified" else 0)

    human_count = len(human_indices)
    if human_count >= 40 and len(set(human_y)) == 2:
        return X_all.iloc[human_indices].reset_index(drop=True), np.asarray(human_y, dtype=int), "human", human_count

    # Hybrid: honor every human label while weak supervision fills unlabeled rows
    y_combined = list(weak_y)
    for idx, lbl in zip(human_indices, human_y):
        y_combined[idx] = lbl

    label_source = "hybrid" if human_count > 0 else "weak_supervision"
    return X_all, np.asarray(y_combined, dtype=int), label_source, human_count


def train_lead_scorer(
    db: Session,
    hs_code: str = "",
    score_after_train: bool = True,
) -> dict:
    """
    Trains & compares LogisticRegression, RandomForest, and GradientBoosting via Stratified CV.
    Persists best model bundle + honest metrics JSON + scores all buyers in DB.
    """
    stmt = select(Buyer)
    if hs_code:
        stmt = stmt.where(Buyer.hs_code == hs_code)
    buyers = db.scalars(stmt).all()

    if len(buyers) < MIN_ROWS_FOR_TRAINING:
        return {
            "status": "insufficient_data",
            "message": f"Need at least {MIN_ROWS_FOR_TRAINING} buyers in DB to train lead scorer (currently {len(buyers)}).",
            "n_samples": len(buyers),
        }

    market_lookup = _build_market_lookup(db)
    X, y, label_source, human_count = _collect_training_data(buyers, market_lookup)

    unique_classes, counts = np.unique(y, return_counts=True)
    if len(unique_classes) < 2 or int(np.min(counts)) < 3:
        return {
            "status": "single_class",
            "message": "Training set needs both qualified and disqualified examples (min 3 per class).",
            "n_samples": len(buyers),
            "class_counts": {int(k): int(v) for k, v in zip(unique_classes, counts)},
        }

    n_folds = max(3, min(5, int(np.min(counts))))
    cv = StratifiedKFold(n_splits=n_folds, shuffle=True, random_state=42)

    candidates = {
        "logistic_regression": Pipeline([
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(C=1.0, max_iter=1000, class_weight="balanced", random_state=42)),
        ]),
        "random_forest": RandomForestClassifier(
            n_estimators=200,
            max_depth=6,
            min_samples_leaf=2,
            class_weight="balanced",
            random_state=42,
        ),
        "gradient_boosting": GradientBoostingClassifier(
            n_estimators=120,
            learning_rate=0.06,
            max_depth=3,
            random_state=42,
        ),
    }

    comparison: List[dict] = []
    best_name = ""
    best_score = -1.0
    best_estimator = None
    best_row_metrics: dict = {}

    for name, est in candidates.items():
        probs = cross_val_predict(est, X, y, cv=cv, method="predict_proba")[:, 1]
        preds = (probs >= 0.5).astype(int)
        roc_auc = float(roc_auc_score(y, probs))
        pr_auc = float(average_precision_score(y, probs))
        f1 = float(f1_score(y, preds, zero_division=0))
        brier = float(brier_score_loss(y, probs))
        p_at_20 = _precision_at_k(y, probs, k=20)

        row_m = {
            "model": name,
            "roc_auc": round(roc_auc, 4),
            "pr_auc": round(pr_auc, 4),
            "f1": round(f1, 4),
            "precision_at_20": round(p_at_20, 4),
            "brier_score": round(brier, 4),
        }
        comparison.append(row_m)

        # Select primarily by PR-AUC + ROC-AUC balance (ideal for B2B lead ranking)
        composite = 0.55 * pr_auc + 0.45 * roc_auc
        if composite > best_score:
            best_score = composite
            best_name = name
            best_estimator = est
            best_row_metrics = row_m

    assert best_estimator is not None
    best_estimator.fit(X, y)
    importances = _extract_global_importances(best_name, best_estimator)

    metrics = {
        "status": "trained",
        "trained_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "hs_code_scope": hs_code or "all",
        "best_model": best_name,
        "cv_folds": n_folds,
        "n_samples": int(len(y)),
        "positive_rate": round(float(np.mean(y)), 4),
        "label_source": label_source,
        "human_labels_count": human_count,
        "best_metrics": best_row_metrics,
        "model_comparison": comparison,
        "feature_importances": importances,
        "feature_names": FEATURE_NAMES,
        "honesty_note": (
            "Model trained on human-verified labels."
            if label_source == "human"
            else "Includes weak-supervision seed labels; collect 40+ human labels via POST /api/buyers/{id}/label to switch to purely human-supervised retraining."
        ),
    }

    bundle = {
        "model_name": best_name,
        "estimator": best_estimator,
        "feature_names": FEATURE_NAMES,
        "feature_importances": importances,
        "trained_at": metrics["trained_at"],
    }
    artifact_path = save_lead_model_bundle(bundle, metrics)
    metrics["artifact_path"] = artifact_path

    scored_count = 0
    if score_after_train:
        score_res = score_buyers_in_db(db, hs_code=hs_code, bundle=bundle)
        scored_count = score_res.get("scored_count", 0)
    metrics["buyers_scored"] = scored_count
    return metrics


def score_buyers_in_db(
    db: Session,
    hs_code: str = "",
    bundle: Optional[Dict[str, Any]] = None,
) -> dict:
    """Runs fast inference using the saved lead scorer bundle and stores probabilities + explanations in DB."""
    if bundle is None:
        bundle = load_lead_model_bundle()
    if bundle is None:
        return {"status": "no_model", "message": "No trained lead scorer artifact found. Call POST /api/ml/train first."}

    stmt = select(Buyer)
    if hs_code:
        stmt = stmt.where(Buyer.hs_code == hs_code)
    buyers = db.scalars(stmt).all()
    if not buyers:
        return {"status": "ok", "scored_count": 0, "tier_counts": {}}

    market_lookup = _build_market_lookup(db)
    X = pd.DataFrame(
        [extract_buyer_feature_row(b, market_lookup) for b in buyers],
        columns=bundle["feature_names"],
    ).fillna(0.0)

    estimator = bundle["estimator"]
    model_name = bundle["model_name"]
    importances = bundle.get("feature_importances") or []
    probs = estimator.predict_proba(X)[:, 1]

    tier_counts: Dict[str, int] = {"A": 0, "B": 0, "C": 0, "D": 0}
    for i, (b, prob) in enumerate(zip(buyers, probs)):
        p = float(prob)
        tier = _prob_to_tier(p)
        tier_counts[tier] = tier_counts.get(tier, 0) + 1
        b.ml_fit_prob = round(p, 4)
        b.ml_tier = tier
        b.ml_explanation_json = _explain_single_row(model_name, estimator, X, i, p, importances)

    db.commit()
    return {
        "status": "ok",
        "model_name": model_name,
        "scored_count": len(buyers),
        "tier_counts": tier_counts,
    }
