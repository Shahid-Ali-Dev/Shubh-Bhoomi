# Shubh Bhoomi — ML Model Card

This document summarizes the **3 machine learning modules** built in `backend/app/ml/`, their data sources, honest labeling policy, evaluation methodology, and known limitations.

---

## 1. Lead Qualification & Fit Scorer (`lead_scorer.py`)

- **Task:** Binary classification & lead-priority ranking — predicts the probability (`ml_fit_prob`, 0–1) that a discovered company is a qualified bulk B2B buyer with reachable, verified outreach info.
- **Tier Mapping:** `A` (≥ 0.78) · `B` (0.55–0.77) · `C` (0.35–0.54) · `D` (< 0.35).
- **Algorithms Compared:** `LogisticRegression` (standardized, balanced), `RandomForestClassifier` (balanced), `GradientBoostingClassifier` — best selected by composite `0.55 × PR-AUC + 0.45 × ROC-AUC`.
- **Evaluation Protocol:** Stratified K-Fold CV (3–5 folds depending on minority class count). Reports `ROC-AUC`, `PR-AUC`, `F1`, `Precision@20`, and `Brier Score` (probability calibration).
- **Features (31 engineered signals in `features.py`):** Website verification status, DNS MX validity, role-mailbox tier (`procurement@` vs `info@` vs free webmail), email/domain alignment, local phone dial-code match, foreign-phone & DIY/retail risk flags, product/bulk/COA/gum-powder cues, GLEIF LEI entity verification, sector flags, and target-market import value & India share.
- **Explainability:** Stores top-3 positive and top-3 negative drivers per scored buyer in `buyers.ml_explanation_json`.
- **Honest Labeling Policy:**
  - `label_source = "weak_supervision"`: Used when zero human labels exist; seed labels come from a deterministic domain-expert heuristic in `features.py`. **High CV scores under weak supervision reflect how well the model generalizes the heuristic — not true conversion rates.**
  - `label_source = "hybrid"`: Used when 1–39 human labels exist via `POST /api/buyers/{id}/label`.
  - `label_source = "human"`: Automatically switches to **purely human-verified labels** once **≥ 40** labeled buyers exist across both classes.

---

## 2. Import Demand Forecaster (`forecaster.py`)

- **Task:** 1-to-2 year ahead country-level import value (USD) & India supplier-share forecasting from multi-year UN Comtrade panels (`market_timeseries`).
- **Models Compared:** `naive_last_value` baseline vs `ridge_linear_trend` vs `holt_damped` (`statsmodels` damped exponential smoothing).
- **Evaluation Protocol:** Rolling-origin 1-step-ahead backtest (`MAE`, `RMSE`, `MAPE%`). Explicitly reports `beats_naive_baseline: true/false`.
- **Uncertainty:** Outputs 80% prediction intervals (`±1.28 × RMSE × √step`).
- **Guardrail:** Refuses to fabricate forecasts when fewer than 3 annual observations exist (`status: "insufficient_history"`).

---

## 3. Canonical Buyer Sector Clustering (`clustering.py`)

- **Task:** Unsupervised segmentation of noisy scraped `industry_sector`, `company_name`, and `buyer_fit_notes` strings into clean B2B buyer groups.
- **Method:** `TfidfVectorizer` (1–2 n-grams) + `KMeans`, auto-selecting `k ∈ [2..6]` by highest **silhouette score**.
- **Output:** Cluster sizes, top TF-IDF keywords, country distribution, and sample member companies.

---

## Retraining & Active Learning Loop

1. Collect human feedback via `POST /api/buyers/{id}/label` (`qualified` / `disqualified` / `duplicate`).
2. Retrain & rescore: `POST /api/ml/train`.
3. Inspect live metrics & label progress: `GET /api/ml/status`.
