# backend/app/services/jobs.py
import asyncio
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set

import pandas as pd

from app.config import ENABLE_PLAYWRIGHT, EXCEL_FILE, get_hs_preset
from app.db.models import HsProduct
from app.db.repository import (
    append_job_log,
    create_or_update_run,
    get_run_with_logs,
    list_runs,
    save_ai_insight,
    update_run_state,
    upsert_buyers_batch,
    upsert_hs_product,
    upsert_market_rows,
)
from app.db.session import SessionLocal
from app.schemas import JobStatus, UpdateRequest
from app.services.comtrade import load_or_fetch_markets
from app.services.excel import build_insights_df, build_sources_df, save_formatted_excel
from app.services.llm import create_gemini_client, generate_ai_insights_with_fallback
from app.services.pipeline_v2 import discover_verified_buyers_v2
from app.services.sheets import is_sheets_configured, sync_all_to_sheets


class JobConflictError(RuntimeError):
    pass


class JobManager:
    """
    Hybrid in-memory + DB-backed JobManager.
    All job metadata, logs, checkpoints, and run metrics persist in Neon Postgres / SQLite
    so jobs survive server restarts and can be resumed from the last completed country.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: Dict[str, JobStatus] = {}
        self._active_job_id: Optional[str] = None

    def create_job(self, req: Optional[UpdateRequest] = None, job_id: Optional[str] = None) -> JobStatus:
        with self._lock:
            if self._active_job_id and self._active_job_id in self._jobs:
                active = self._jobs[self._active_job_id]
                if active.status in ("queued", "running"):
                    raise JobConflictError(f"Job {active.job_id} is already running ({active.step}).")

            jid = job_id or uuid.uuid4().hex[:10]
            job = JobStatus(
                job_id=jid,
                status="queued",
                step="Queued",
                progress_pct=0,
                started_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                logs=[],
            )
            self._jobs[jid] = job
            self._active_job_id = jid
            if len(self._jobs) > 30:
                oldest = list(self._jobs.keys())[0]
                del self._jobs[oldest]

        if req is not None:
            try:
                preset = get_hs_preset(req.hs_code, req.product_name)
                with SessionLocal() as db:
                    upsert_hs_product(
                        db,
                        req.hs_code,
                        preset["product_name"],
                        sector_terms=req.sector_terms,
                        google_sheet_id=req.custom_sheet_id or None,
                    )
                    create_or_update_run(
                        db=db,
                        job_id=jid,
                        hs_code=req.hs_code,
                        product_name=preset["product_name"],
                        period=req.period,
                        selection_mode=req.selection_mode,
                        target_countries=[],
                        buyers_per_country=req.buyers_per_country,
                        max_total_buyers=req.max_total_buyers,
                        request_json=req.model_dump(),
                    )
            except Exception as exc:
                print(f"[WARN] Could not persist initial job row: {exc}")

        return job.model_copy(deep=True)

    def get_job(self, job_id: str) -> Optional[JobStatus]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job:
                return job.model_copy(deep=True)
        # Fallback to DB (survives Render restarts!)
        try:
            with SessionLocal() as db:
                row = get_run_with_logs(db, job_id)
                if row:
                    return JobStatus(
                        job_id=row["job_id"],
                        status=row["status"],
                        step=row["step"],
                        progress_pct=row["progress_pct"],
                        started_at=row["started_at"],
                        finished_at=row["finished_at"],
                        runtime_sec=row["runtime_sec"],
                        logs=row["logs"],
                        summary=row["summary"],
                        error=row["error"],
                    )
        except Exception:
            pass
        return None

    def list_jobs(self) -> List[JobStatus]:
        with self._lock:
            mem_jobs = [j.model_copy(deep=True) for j in reversed(list(self._jobs.values()))]
        if mem_jobs:
            return mem_jobs
        try:
            with SessionLocal() as db:
                rows = list_runs(db, limit=20)
                return [
                    JobStatus(
                        job_id=r["Run ID"],
                        status=r["Status"].lower() if r["Status"].lower() in ("queued", "running", "completed", "failed") else "completed",
                        step=r["Status"],
                        progress_pct=100 if r["Status"] == "COMPLETED" else 0,
                        started_at=r["Timestamp (UTC)"],
                        runtime_sec=r["Runtime (s)"],
                        logs=[],
                    )
                    for r in rows
                ]
        except Exception:
            return []

    def _update(self, job_id: str, **kwargs) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job:
                for k, v in kwargs.items():
                    if hasattr(job, k):
                        setattr(job, k, v)
        try:
            db_fields = {}
            for k in ("status", "step", "progress_pct", "runtime_sec", "error"):
                if k in kwargs:
                    db_fields[k] = kwargs[k]
            if "summary" in kwargs:
                db_fields["summary_json"] = kwargs["summary"]
            if "metrics" in kwargs:
                db_fields["metrics_json"] = kwargs["metrics"]
            if "checkpoint" in kwargs:
                db_fields["checkpoint_json"] = kwargs["checkpoint"]
            if "target_countries" in kwargs:
                db_fields["target_countries_json"] = kwargs["target_countries"]
            if kwargs.get("finished_at"):
                db_fields["finished_at"] = datetime.now(timezone.utc)
            if db_fields:
                with SessionLocal() as db:
                    update_run_state(db, job_id, **db_fields)
        except Exception:
            pass

    def _log(self, job_id: str, msg: str) -> None:
        print(msg)
        with self._lock:
            job = self._jobs.get(job_id)
            if job:
                job.logs.append(msg)
                if len(job.logs) > 200:
                    job.logs = job.logs[-200:]
        try:
            lvl = "ERROR" if "[ERROR]" in msg else ("WARN" if "[WARN]" in msg else "INFO")
            with SessionLocal() as db:
                append_job_log(db, job_id, msg, level=lvl)
        except Exception:
            pass

    def run_pipeline(
        self,
        job_id: str,
        req: UpdateRequest,
        resume_from_checkpoint: Optional[dict] = None,
    ) -> None:
        t0 = time.time()
        def log(m: str) -> None:
            self._log(job_id, m)

        try:
            preset = get_hs_preset(req.hs_code, req.product_name)
            product_name = preset["product_name"]
            effective_sector_terms = req.sector_terms.strip()
            effective_sheet_id = req.custom_sheet_id.strip()
            try:
                with SessionLocal() as db:
                    prod_row = db.get(HsProduct, req.hs_code)
                    if prod_row:
                        if not effective_sector_terms and prod_row.sector_terms:
                            effective_sector_terms = prod_row.sector_terms
                        if not effective_sheet_id and prod_row.google_sheet_id:
                            effective_sheet_id = prod_row.google_sheet_id
            except Exception:
                pass
            self._update(job_id, status="running", step="Fetching UN Comtrade market stats", progress_pct=10)

            # Support optional multi-year UN Comtrade ingestion for time-series forecasting
            periods_to_fetch = list(dict.fromkeys([*(req.periods or []), req.period]))
            df_markets = pd.DataFrame()
            for yr in periods_to_fetch:
                yr_df = load_or_fetch_markets(
                    hs_code=req.hs_code,
                    product_name=product_name,
                    period=yr,
                    selection_mode=req.selection_mode,
                    top_n_countries=req.top_n_countries,
                    force_refresh=req.refresh_markets,
                    log_fn=log,
                )
                if not yr_df.empty:
                    try:
                        with SessionLocal() as db:
                            upsert_market_rows(db, req.hs_code, yr, yr_df)
                    except Exception as db_exc:
                        log(f"[WARN] Could not save {yr} market rows to DB: {str(db_exc)[:80]}")
                if yr == req.period:
                    df_markets = yr_df

            if df_markets.empty:
                raise RuntimeError("No market data returned from UN Comtrade.")

            countries = df_markets["Country"].tolist()
            completed_countries: Set[str] = set((resume_from_checkpoint or {}).get("completed_countries") or [])
            checkpoint_state = {
                "completed_countries": sorted(completed_countries),
                "total_countries": len(countries),
            }
            self._update(
                job_id,
                target_countries=countries,
                checkpoint=checkpoint_state,
                step=f"Discovering buyers across {len(countries)} market(s) (async v2)",
                progress_pct=25,
            )

            allow_pw = bool(req.use_playwright and ENABLE_PLAYWRIGHT)
            if req.use_playwright and not ENABLE_PLAYWRIGHT:
                log("[INFO] use_playwright requested but ENABLE_PLAYWRIGHT=false on server; using httpx only.")

            total_new_in_db = 0
            total_saved_in_db = 0

            def on_country_done(
                country_name: str,
                rows: List[dict],
                _met: dict,
                done_idx: int,
                total_idx: int,
            ) -> None:
                nonlocal total_new_in_db, total_saved_in_db
                # Persist & checkpoint EVERY completed country immediately (survives crashes!)
                try:
                    with SessionLocal() as db:
                        saved_cnt, new_cnt = upsert_buyers_batch(db, rows, hs_code=req.hs_code, job_id=job_id)
                        total_saved_in_db += saved_cnt
                        total_new_in_db += new_cnt
                except Exception as exc:
                    log(f"[WARN] DB upsert failed for {country_name}: {str(exc)[:90]}")

                completed_countries.add(country_name)
                pct = 25 + int((done_idx / max(total_idx, 1)) * 55)
                self._update(
                    job_id,
                    checkpoint={
                        "completed_countries": sorted(completed_countries),
                        "total_countries": total_idx,
                    },
                    step=f"Saved {country_name} ({done_idx}/{total_idx})",
                    progress_pct=min(pct, 80),
                )

            def on_stage_progress(stage_label: str) -> None:
                self._update(job_id, step=stage_label)

            df_buyers, _final_records, agg_metrics = asyncio.run(
                discover_verified_buyers_v2(
                    hs_code=req.hs_code,
                    product_name=product_name,
                    target_countries=countries,
                    buyers_per_country=req.buyers_per_country,
                    max_total_buyers=req.max_total_buyers,
                    allow_playwright=allow_pw,
                    verify_mx=req.verify_mx,
                    verify_gleif=req.verify_gleif,
                    check_robots=req.check_robots,
                    already_completed_countries=completed_countries,
                    log_fn=log,
                    on_country_done=on_country_done,
                    on_stage_progress=on_stage_progress,
                    custom_sector_terms=effective_sector_terms,
                )
            )
            log(
                f"[PERF] Async v2 finished {len(df_buyers)} buyer(s) in "
                f"{agg_metrics['total_elapsed_sec']}s ({agg_metrics['buyers_per_min']} buyers/min, "
                f"LLM calls={agg_metrics.get('total_llm_calls', 0)})"
            )

            insights_dict = None
            df_insights = None
            if req.generate_insights and not df_buyers.empty:
                self._update(job_id, step="Generating AI market recommendations", progress_pct=84)
                gemini_client = create_gemini_client()
                try:
                    # Exclude foreign-phone exporters, unconfirmed, and retail-flagged shops from AI recommendations
                    notes_col = df_buyers["Buyer Fit / Notes"].fillna("").astype(str) if "Buyer Fit / Notes" in df_buyers.columns else pd.Series("", index=df_buyers.index)
                    status_col = df_buyers["Website Status"].fillna("").astype(str) if "Website Status" in df_buyers.columns else pd.Series("", index=df_buyers.index)
                    clean_mask = (
                        status_col.str.contains("VERIFIED", case=False, na=False)
                        & ~notes_col.str.contains("Foreign phone|Retail cues|Small-pack|DIY", case=False, na=False)
                    )
                    ai_buyers_df = df_buyers[clean_mask].head(40)
                    if ai_buyers_df.empty:
                        ai_buyers_df = df_buyers.head(40)
                    payload, model_used = generate_ai_insights_with_fallback(
                        gemini_client=gemini_client,
                        hs_code=req.hs_code,
                        product_name=product_name,
                        df_markets=df_markets,
                        df_buyers=ai_buyers_df,
                        log_fn=log,
                    )
                    insights_dict = payload.model_dump()
                    insights_dict["hs_code"] = req.hs_code
                    insights_dict["product_name"] = product_name
                    insights_dict["period"] = req.period
                    insights_dict["generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                    df_insights = build_insights_df(insights_dict)
                    try:
                        with SessionLocal() as db:
                            save_ai_insight(db, insights_dict, model_used=model_used, job_id=job_id)
                    except Exception:
                        pass
                    log(f"[AI Insights] Generated recommendations via {model_used}")
                except Exception as e:
                    log(f"[WARN] AI insights step skipped ({str(e)[:90]})")
                finally:
                    if gemini_client is not None:
                        gemini_client.close()

            df_sources = build_sources_df(req.hs_code, product_name, countries, req.period)
            val_col = next((c for c in df_markets.columns if "import value" in c.lower()), "Total Import Value (USD)")
            total_usd = round(float(df_markets[val_col].sum())) if val_col in df_markets.columns else 0
            buyers_count = len(df_buyers)
            direct_count = 0
            if not df_buyers.empty:
                direct_count = sum(
                    1 for _, r in df_buyers.iterrows()
                    if r.get("Email") or r.get("Phone") or r.get("WhatsApp")
                )
            direct_pct = round((direct_count / buyers_count) * 100, 1) if buyers_count else 0.0
            runtime_sec = round(time.time() - t0, 1)

            history_entry = {
                "Run ID": job_id,
                "Timestamp (UTC)": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                "Product / HS Code": f"HS {req.hs_code} — {preset['label']}",
                "Period": req.period,
                "Mode": req.selection_mode,
                "Target Countries": ", ".join(countries[:8]) + ("…" if len(countries) > 8 else ""),
                "Total Import USD": total_usd,
                "Buyers Saved": buyers_count,
                "Direct Contact %": f"{direct_pct}%",
                "Status": "COMPLETED",
                "Runtime (s)": runtime_sec,
            }

            sheet_url = None
            df_history = None
            if req.sync_sheets and is_sheets_configured(sheet_id=effective_sheet_id):
                self._update(job_id, step="Syncing formatted tabs to Google Sheets", progress_pct=93)
                try:
                    sheet_url, df_history = sync_all_to_sheets(
                        df_markets=df_markets,
                        df_buyers=df_buyers,
                        df_sources=df_sources,
                        df_insights=df_insights,
                        history_entry=history_entry,
                        hs_code=req.hs_code,
                        product_name=product_name,
                        period=req.period,
                        sheet_id=effective_sheet_id,
                    )
                    log(f"[SUCCESS] Google Sheet updated: {sheet_url}")
                except Exception as e:
                    log(f"[WARN] Google Sheets sync failed (data still safely saved in DB): {str(e)[:90]}")

            try:
                save_formatted_excel(
                    df_markets=df_markets,
                    df_buyers=df_buyers.head(1000),
                    df_sources=df_sources,
                    df_insights=df_insights,
                    df_history=df_history,
                    output_path=EXCEL_FILE,
                )
                log(f"[SUCCESS] Saved local Excel workbook: {EXCEL_FILE}")
            except Exception as e:
                log(f"[WARN] Could not save local Excel copy: {str(e)[:80]}")

            summary = {
                "hs_code": req.hs_code,
                "product_name": product_name,
                "countries": countries,
                "total_import_usd": total_usd,
                "buyers_saved": total_saved_in_db or buyers_count,
                "new_buyers": total_new_in_db,
                "direct_contact_pct": direct_pct,
                "buyers_per_min": agg_metrics.get("buyers_per_min", 0.0),
                "sheet_url": sheet_url,
                "insights_generated": df_insights is not None,
            }
            self._update(
                job_id,
                status="completed",
                step="Completed",
                progress_pct=100,
                finished_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                runtime_sec=runtime_sec,
                metrics=agg_metrics,
                summary=summary,
            )
            log(f"[DONE] Total runtime: {runtime_sec:.1f}s · {total_new_in_db} new buyer(s) added to DB")
        except Exception as e:
            runtime_sec = round(time.time() - t0, 1)
            log(f"[ERROR] Pipeline failed: {e}")
            self._update(
                job_id,
                status="failed",
                step="Failed",
                finished_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                runtime_sec=runtime_sec,
                error=str(e),
            )
        finally:
            with self._lock:
                if self._active_job_id == job_id:
                    self._active_job_id = None


job_manager = JobManager()
