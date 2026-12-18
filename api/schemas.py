from typing import Annotated, Literal

from pydantic import BaseModel, Field

Text = Annotated[str, Field(max_length=10_000)]


class CreateJobRequest(BaseModel):
    job_type: Literal["memo", "checklist", "wsp"]
    client_id: str = Field(max_length=64)
    inputs: list[Text] = Field(default_factory=list, max_length=10)


class CreateJobResponse(BaseModel):
    job_id: str
    status: Literal["queued"]


class JobStatusResponse(BaseModel):
    job_id: str
    status: Literal["queued", "running", "ready", "error", "finalized"]
    message: str | None = None
    artifact_url: str | None = None


class FinalizeRequest(BaseModel):
    reviewer: str = Field(min_length=1, max_length=200)


class FinalizeResponse(BaseModel):
    job_id: str
    locked: bool
    draft_sha256: str
    provenance_sha256: str
