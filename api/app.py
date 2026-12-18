"""The local job API. It answers this machine only, and every request needs the token."""
import hmac

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse

from api import jobs
from api.schemas import (
    CreateJobRequest,
    CreateJobResponse,
    FinalizeRequest,
    FinalizeResponse,
    JobStatusResponse,
)
from settings import settings

app = FastAPI(title="RegDesk API", version="0.2.0")
LOCAL = {"127.0.0.1", "::1"}


def allowed(request: Request, authorization: str = Header(default="")) -> None:
    if not request.client or request.client.host not in LOCAL:
        raise HTTPException(403, "Local requests only")
    if not settings.api_token:
        raise HTTPException(503, "Set REGDESK_API_TOKEN first")
    if not hmac.compare_digest(authorization.encode(), f"Bearer {settings.api_token}".encode()):
        raise HTTPException(401, "Missing or wrong token")


def find(job_id: str) -> dict:
    if job_id not in jobs.JOBS:
        raise HTTPException(404, "Job not found")
    return jobs.JOBS[job_id]


@app.get("/status")
@app.get("/health", include_in_schema=False)
def status() -> dict:
    return {"status": "OK"}


@app.post("/v1/jobs", response_model=CreateJobResponse, dependencies=[Depends(allowed)])
def create_job(request: CreateJobRequest):
    try:
        return CreateJobResponse(job_id=jobs.start(request), status="queued")
    except ValueError:
        raise HTTPException(404, "Unknown client") from None


@app.get("/v1/jobs/{job_id}", response_model=JobStatusResponse, dependencies=[Depends(allowed)])
def job_status(job_id: str):
    job = find(job_id)
    url = f"/v1/jobs/{job_id}/artifact" if job.get("package") else None
    return JobStatusResponse(job_id=job_id, status=job["status"], message=job.get("message"), artifact_url=url)


@app.get("/v1/jobs/{job_id}/artifact", dependencies=[Depends(allowed)])
def job_artifact(job_id: str):
    job = find(job_id)
    if not job.get("package"):
        raise HTTPException(404, "Not ready")
    return FileResponse(job["package"], filename="package.zip", media_type="application/zip")


@app.post("/v1/jobs/{job_id}/finalize", response_model=FinalizeResponse, dependencies=[Depends(allowed)])
def finalize(job_id: str, request: FinalizeRequest):
    find(job_id)
    try:
        filed = jobs.finalize_job(job_id, request.reviewer)
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    return FinalizeResponse(job_id=job_id, locked=filed["locked"], draft_sha256=filed["draft_sha256"],
                            provenance_sha256=filed["provenance_sha256"])
