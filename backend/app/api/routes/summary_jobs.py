from fastapi import APIRouter

from app.api.deps import AccessibleSummaryJob
from app.models import (
    SummaryJobPublic,
)

router = APIRouter(prefix="/summary-jobs", tags=["summary-jobs"])


@router.get("/{job_id}", response_model=SummaryJobPublic)
def read_summary_job(summary_job: AccessibleSummaryJob) -> SummaryJobPublic:
    return SummaryJobPublic.model_validate(summary_job)
