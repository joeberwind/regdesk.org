"""Draft in the background. Jobs live in memory, so a restart forgets them (the files stay)."""
from __future__ import annotations

import json
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor

from loguru import logger

from api.router import RoutingPolicy, save_routing_decision
from api.schemas import CreateJobRequest
from clients import require_client
from drafts import finalize, write_word
from rag_backend import generate
from settings import settings

ROUTES = {"memo": "risk_memo", "checklist": "supervisory_checklist", "wsp": "wsp_addendum"}
POLICY = RoutingPolicy.load()
JOBS: dict[str, dict] = {}
LOCK = threading.Lock()
EXECUTOR = ThreadPoolExecutor(max_workers=1)  # one model on one machine: draft one at a time


def start(request: CreateJobRequest) -> str:
    require_client(request.client_id)
    job_id = uuid.uuid4().hex
    JOBS[job_id] = {"status": "queued", "client_id": request.client_id}
    EXECUTOR.submit(run, job_id, request)
    return job_id


def run(job_id: str, request: CreateJobRequest) -> None:
    job = JOBS[job_id]
    try:
        job["status"] = "running"
        started = time.time()
        folder = settings.deliverables_dir / request.client_id / job_id
        folder.mkdir(parents=True, mode=0o700)
        question = "\n".join(request.inputs)
        decision = POLICY.decide(requested_task=f"{request.job_type} {question}".strip(),
                                 client_slug=request.client_id, explicit_route_id=ROUTES[request.job_type])
        result = generate(request.job_type, request.client_id, question)
        word = write_word(result, folder / f"{request.job_type}.docx")
        record = {
            "job_id": job_id, "client_id": request.client_id, "job_type": request.job_type,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
            "seconds": round(time.time() - started, 1), "inputs": request.inputs,
            "route": decision.route_id, "retrieval": decision.retrieval, "model": result.model,
            "statements": [vars(s) for s in result.statements],
            "sources": result.sources}
        (folder / "retrieval.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
        save_routing_decision(decision, folder)
        with zipfile.ZipFile(folder / "package.zip", "w", zipfile.ZIP_DEFLATED) as z:
            for path in (word, folder / "retrieval.json", folder / "routing_decision.json"):
                z.write(path, path.name)
        job.update(word=word, record=record, package=folder / "package.zip", status="ready")
    except Exception as error:  # the job must end in a state the caller can see
        logger.exception("Job {} failed", job_id)
        job.update(status="error", message=f"Drafting failed ({type(error).__name__}). See the server log.")


def finalize_job(job_id: str, reviewer: str) -> dict:
    with LOCK:  # two requests at once can't file the same draft twice
        job = JOBS[job_id]
        if job["status"] != "ready":
            raise ValueError("only a finished draft that hasn't been finalized can be finalized")
        filed = finalize(job["word"], job["record"], reviewer)
        job["status"] = "finalized"
        return filed
