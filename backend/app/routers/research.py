# backend/app/routers/research.py
from typing import List

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException

from app.schemas import JobStatus, UpdateRequest
from app.services.jobs import JobConflictError, job_manager
from app.utils import verify_demo_passcode

router = APIRouter(prefix="/api/jobs", tags=["Research Jobs"])


@router.post("/run", response_model=JobStatus, status_code=202)
def trigger_research_job(
    req: UpdateRequest,
    background_tasks: BackgroundTasks,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
):
    verify_demo_passcode(x_demo_passcode)
    try:
        job = job_manager.create_job(req=req)
    except JobConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))

    background_tasks.add_task(job_manager.run_pipeline, job.job_id, req)
    return job


@router.get("/{job_id}", response_model=JobStatus)
def get_job_status(job_id: str):
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
    return job


@router.get("", response_model=List[JobStatus])
def list_recent_jobs():
    return job_manager.list_jobs()
