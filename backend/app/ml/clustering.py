# backend/app/ml/clustering.py
from datetime import datetime, timezone
from typing import Dict, List, Optional

import numpy as np
from sklearn.cluster import KMeans
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import silhouette_score
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Buyer
from app.ml.registry import save_cluster_report


def cluster_buyers(
    db: Session,
    hs_code: str = "",
    n_clusters: Optional[int] = None,
) -> dict:
    """
    Clusters noisy scraped industry sectors + company descriptors using TF-IDF + KMeans.
    Auto-selects k in [2..6] by silhouette score when n_clusters is omitted.
    """
    stmt = select(Buyer)
    if hs_code:
        stmt = stmt.where(Buyer.hs_code == hs_code)
    buyers = db.scalars(stmt).all()

    if len(buyers) < 6:
        return {
            "status": "insufficient_data",
            "message": f"Need at least 6 buyers to cluster sectors (currently {len(buyers)}).",
            "n_buyers": len(buyers),
            "clusters": [],
        }

    texts: List[str] = [
        f"{b.industry_sector or ''} {b.company_name or ''} {b.buyer_fit_notes or ''}".strip()
        for b in buyers
    ]
    vec = TfidfVectorizer(
        stop_words="english",
        ngram_range=(1, 2),
        max_features=300,
        min_df=1,
    )
    matrix = vec.fit_transform(texts)
    feature_names = np.asarray(vec.get_feature_names_out())

    max_k = min(6, len(buyers) - 1)
    if n_clusters is not None:
        best_k = max(2, min(n_clusters, max_k))
        best_model = KMeans(n_clusters=best_k, n_init=10, random_state=42).fit(matrix)
        best_sil = float(silhouette_score(matrix, best_model.labels_)) if len(set(best_model.labels_)) > 1 else 0.0
    else:
        best_k = 2
        best_sil = -1.0
        best_model = None
        for k in range(2, max_k + 1):
            km = KMeans(n_clusters=k, n_init=10, random_state=42).fit(matrix)
            if len(set(km.labels_)) < 2:
                continue
            sil = float(silhouette_score(matrix, km.labels_))
            if sil > best_sil:
                best_sil = sil
                best_k = k
                best_model = km
        if best_model is None:
            best_model = KMeans(n_clusters=2, n_init=10, random_state=42).fit(matrix)
            best_sil = 0.0

    labels = best_model.labels_
    centroids = best_model.cluster_centers_

    clusters_out: List[dict] = []
    for cid in range(best_k):
        member_indices = [i for i, lbl in enumerate(labels) if lbl == cid]
        if not member_indices:
            continue
        top_term_idx = np.argsort(-centroids[cid])[:5]
        top_keywords = [str(feature_names[idx]) for idx in top_term_idx]
        cluster_label = " · ".join(top_keywords[:3]).title()
        members = [buyers[i] for i in member_indices]
        by_country: Dict[str, int] = {}
        for m in members:
            by_country[m.country] = by_country.get(m.country, 0) + 1

        clusters_out.append({
            "cluster_id": int(cid),
            "label": cluster_label,
            "top_keywords": top_keywords,
            "count": len(members),
            "countries": dict(sorted(by_country.items(), key=lambda x: x[1], reverse=True)[:5]),
            "sample_companies": [
                {"id": m.id, "company_name": m.company_name, "country": m.country}
                for m in members[:5]
            ],
        })

    clusters_out.sort(key=lambda x: x["count"], reverse=True)
    report = {
        "status": "ok",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "hs_code_scope": hs_code or "all",
        "n_buyers": len(buyers),
        "n_clusters": best_k,
        "silhouette_score": round(best_sil, 4),
        "clusters": clusters_out,
    }
    save_cluster_report(report)
    return report
