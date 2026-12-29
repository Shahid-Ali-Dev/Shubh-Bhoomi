# backend/app/routers/runs.py
import asyncio
import json

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.db.repository import compute_run_diff, get_run_with_logs, list_runs
from app.db.session import SessionLocal, get_db
from app.schemas import JobStatus, UpdateRequest
from app.services.jobs import JobConflictError, job_manager
from app.utils import verify_demo_passcode

router = APIRouter(prefix="/api", tags=["Runs & Streaming"])


@router.get("/runs")
def get_run_history(limit: int = Query(default=30, ge=1, le=200), db: Session = Depends(get_db)):
    return {"items": list_runs(db, limit=limit)}


@router.get("/runs/{job_id}")
def get_run_detail(job_id: str, db: Session = Depends(get_db)):
    data = get_run_with_logs(db, job_id)
    if not data:
        raise HTTPException(status_code=404, detail=f"Run '{job_id}' not found.")
    return data


@router.get("/runs/{job_id}/diff")
def get_run_diff(job_id: str, db: Session = Depends(get_db)):
    diff = compute_run_diff(db, job_id)
    if not diff:
        raise HTTPException(status_code=404, detail=f"Run '{job_id}' not found.")
    return diff


@router.get("/jobs/{job_id}/stream")
async def stream_job_progress(job_id: str):
    """Server-Sent Events (SSE) stream of live job progress & logs — replaces aggressive polling."""

    async def event_gen():
        last_log_idx = 0
        while True:
            with SessionLocal() as db:
                row = get_run_with_logs(db, job_id, log_limit=300)
            if not row:
                yield f"event: error\ndata: {json.dumps({'detail': 'Job not found'})}\n\n"
                return

            logs = row.get("logs", [])
            new_logs = logs[last_log_idx:]
            last_log_idx = len(logs)

            payload = {
                "job_id": row["job_id"],
                "status": row["status"],
                "step": row["step"],
                "progress_pct": row["progress_pct"],
                "new_logs": new_logs,
                "runtime_sec": row["runtime_sec"],
                "summary": row["summary"],
                "error": row["error"],
            }
            yield f"data: {json.dumps(payload)}\n\n"

            if row["status"] in ("completed", "failed"):
                yield "event: done\ndata: {}\n\n"
                return
            await asyncio.sleep(1.5)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/jobs/{job_id}/resume", response_model=JobStatus, status_code=202)
def resume_job_from_checkpoint(
    job_id: str,
    background_tasks: BackgroundTasks,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    row = get_run_with_logs(db, job_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
    if row["status"] in ("queued", "running"):
        raise HTTPException(status_code=409, detail=f"Job '{job_id}' is already running.")

    req = UpdateRequest(
        hs_code=row["hs_code"],
        product_name=row["product_name"],
        period=row["period"],
        selection_mode=row["selection_mode"],
        top_n_countries=max(1, len(row["target_countries"]) or 3),
        buyers_per_country=max(1, row["buyers_per_country"]),
        max_total_buyers=row["max_total_buyers"],
        sync_sheets=False,
    )
    try:
        job = job_manager.create_job(req=req, job_id=job_id)
    except JobConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))

    background_tasks.add_task(
        job_manager.run_pipeline, job.job_id, req, row.get("checkpoint") or {}
    )
    return job
