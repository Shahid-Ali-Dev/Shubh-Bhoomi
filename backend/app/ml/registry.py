# backend/app/ml/registry.py
import json
from pathlib import Path
from typing import Any, Dict, Optional

import joblib

from app.config import DATA_DIR

ML_ARTIFACTS_DIR = DATA_DIR / "artifacts" / "ml"
LEAD_MODEL_PATH = ML_ARTIFACTS_DIR / "lead_scorer.joblib"
LEAD_METRICS_PATH = ML_ARTIFACTS_DIR / "lead_scorer_metrics.json"
CLUSTER_REPORT_PATH = ML_ARTIFACTS_DIR / "clusters_report.json"


def ensure_artifacts_dir() -> Path:
    ML_ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    return ML_ARTIFACTS_DIR


def save_lead_model_bundle(bundle: Dict[str, Any], metrics: Dict[str, Any]) -> str:
    ensure_artifacts_dir()
    joblib.dump(bundle, LEAD_MODEL_PATH)
    LEAD_METRICS_PATH.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return str(LEAD_MODEL_PATH)


def load_lead_model_bundle() -> Optional[Dict[str, Any]]:
    if not LEAD_MODEL_PATH.exists():
        return None
    try:
        return joblib.load(LEAD_MODEL_PATH)
    except Exception:
        return None


def save_cluster_report(report: Dict[str, Any]) -> None:
    ensure_artifacts_dir()
    CLUSTER_REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")


def load_ml_metrics() -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "lead_scorer_trained": LEAD_MODEL_PATH.exists(),
        "lead_scorer_metrics": None,
        "clusters_report": None,
    }
    if LEAD_METRICS_PATH.exists():
        try:
            out["lead_scorer_metrics"] = json.loads(LEAD_METRICS_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    if CLUSTER_REPORT_PATH.exists():
        try:
            out["clusters_report"] = json.loads(CLUSTER_REPORT_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return out
