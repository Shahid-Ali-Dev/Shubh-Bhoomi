# backend/app/services/jobs.py
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from app.config import EXCEL_FILE, get_hs_preset
from app.schemas import JobStatus, UpdateRequest
from app.services.comtrade import load_or_fetch_markets
from app.services.excel import build_insights_df, build_sources_df, save_formatted_excel
from app.services.llm import create_gemini_client, generate_ai_insights_with_fallback
from app.services.scraper import discover_verified_buyers
from app.services.sheets import is_sheets_configured, sync_all_to_sheets


class JobConflictError(RuntimeError):
    pass


class JobManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: Dict[str, JobStatus] = {}
        self._active_job_id: Optional[str] = None

    def create_job(self) -> JobStatus:
        with self._lock:
            if self._active_job_id and self._active_job_id in self._jobs:
                active = self._jobs[self._active_job_id]
                if active.status in ("queued", "running"):
                    raise JobConflictError(f"Job {active.job_id} is already running ({active.step}).")

            job_id = uuid.uuid4().hex[:10]
            job = JobStatus(
                job_id=job_id,
                status="queued",
                step="Queued",
                progress_pct=0,
                started_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                logs=[],
            )
            self._jobs[job_id] = job
            self._active_job_id = job_id
            # Retain last 20 jobs in memory
            if len(self._jobs) > 20:
                oldest = list(self._jobs.keys())[0]
                del self._jobs[oldest]
            return job.model_copy(deep=True)

    def get_job(self, job_id: str) -> Optional[JobStatus]:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.model_copy(deep=True) if job else None

    def list_jobs(self) -> List[JobStatus]:
        with self._lock:
            return [j.model_copy(deep=True) for j in reversed(list(self._jobs.values()))]

    def _update(self, job_id: str, **kwargs) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            for k, v in kwargs.items():
                setattr(job, k, v)

    def _log(self, job_id: str, msg: str) -> None:
        print(msg)
        with self._lock:
            job = self._jobs.get(job_id)
            if job:
                job.logs.append(msg)
                if len(job.logs) > 80:
                    job.logs = job.logs[-80:]

    def run_pipeline(self, job_id: str, req: UpdateRequest) -> None:
        t0 = time.time()
        log = lambda m: self._log(job_id, m)

        try:
            preset = get_hs_preset(req.hs_code, req.product_name)
            product_name = preset["product_name"]
            self._update(job_id, status="running", step="Fetching UN Comtrade market stats", progress_pct=10)

            df_markets = load_or_fetch_markets(
                hs_code=req.hs_code,
                product_name=product_name,
                period=req.period,
                selection_mode=req.selection_mode,
                top_n_countries=req.top_n_countries,
                force_refresh=req.refresh_markets,
                log_fn=log,
            )
            if df_markets.empty:
                raise RuntimeError("No market data returned from UN Comtrade.")

            countries = df_markets["Country"].tolist()
            self._update(job_id, step=f"Discovering buyers across {', '.join(countries)}", progress_pct=30)

            def on_country_done(idx: int, total: int, name: str) -> None:
                pct = 30 + int((idx / max(total, 1)) * 45)
                self._update(job_id, step=f"Finished {name} ({idx}/{total})", progress_pct=pct)

            df_buyers = discover_verified_buyers(
                hs_code=req.hs_code,
                product_name=product_name,
                target_countries=countries,
                buyers_per_country=req.buyers_per_country,
                refresh_buyers=req.refresh_buyers,
                log_fn=log,
                on_country_done=on_country_done,
            )

            insights_dict = None
            df_insights = None
            if req.generate_insights:
                self._update(job_id, step="Generating AI market recommendations", progress_pct=80)
                gemini_client = create_gemini_client()
                try:
                    payload, model_used = generate_ai_insights_with_fallback(
                        gemini_client=gemini_client,
                        hs_code=req.hs_code,
                        product_name=product_name,
                        df_markets=df_markets,
                        df_buyers=df_buyers,
                        log_fn=log,
                    )
                    insights_dict = payload.model_dump()
                    insights_dict["hs_code"] = req.hs_code
                    insights_dict["product_name"] = product_name
                    insights_dict["generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                    df_insights = build_insights_df(insights_dict)
                    log(f"[AI Insights] Generated recommendations via {model_used}")
                except Exception as e:
                    log(f"[WARN] AI insights step skipped ({str(e)[:90]})")
                finally:
                    if gemini_client is not None:
                        gemini_client.close()

            df_sources = build_sources_df(req.hs_code, product_name, countries, req.period)
            total_usd = round(float(df_markets["2024 Total Import Value (USD)"].sum()))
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
                "Target Countries": ", ".join(countries),
                "Total Import USD": total_usd,
                "Buyers Saved": buyers_count,
                "Direct Contact %": f"{direct_pct}%",
                "Status": "COMPLETED",
                "Runtime (s)": runtime_sec,
            }

            sheet_url = None
            df_history = None
            if req.sync_sheets and is_sheets_configured():
                self._update(job_id, step="Syncing formatted tabs to Google Sheets", progress_pct=92)
                sheet_url, df_history = sync_all_to_sheets(
                    df_markets=df_markets,
                    df_buyers=df_buyers,
                    df_sources=df_sources,
                    df_insights=df_insights,
                    history_entry=history_entry,
                )
                log(f"[SUCCESS] Google Sheet updated: {sheet_url}")

            try:
                save_formatted_excel(
                    df_markets=df_markets,
                    df_buyers=df_buyers,
                    df_sources=df_sources,
                    df_insights=df_insights,
                    df_history=df_history,
                    output_path=EXCEL_FILE,
                )
                log(f"[SUCCESS] Saved local Excel workbook: {EXCEL_FILE}")
            except Exception as e:
                log(f"[WARN] Could not save local Excel copy: {str(e)[:80]}")

            self._update(
                job_id,
                status="completed",
                step="Completed",
                progress_pct=100,
                finished_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                runtime_sec=runtime_sec,
                summary={
                    "hs_code": req.hs_code,
                    "product_name": product_name,
                    "countries": countries,
                    "total_import_usd": total_usd,
                    "buyers_saved": buyers_count,
                    "direct_contact_pct": direct_pct,
                    "sheet_url": sheet_url,
                    "insights_generated": df_insights is not None,
                },
            )
            log(f"[DONE] Total runtime: {runtime_sec:.1f}s")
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