import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlmodel import Session, select

from app.api.deps import AccessibleSummaryJob, SessionDep
from app.models import SummaryJob, SummaryJobPublic, get_datetime_utc
from app.summary_events import TERMINAL_STATUSES, append_event, latest_seq, read_batch
from app.summary_tasks import enqueue_summary_job

router = APIRouter(prefix="/summary-jobs", tags=["summary-jobs"])


@router.get("/{job_id}", response_model=SummaryJobPublic)
def read_summary_job(summary_job: AccessibleSummaryJob) -> SummaryJobPublic:
    return SummaryJobPublic.model_validate(summary_job)


def get_event_cursor(
    job: AccessibleSummaryJob,
    session: SessionDep,
    after: Annotated[int, Query(ge=0)] = 0,
) -> tuple[uuid.UUID, int]:
    job_id = job.id

    latest = latest_seq(session, job_id)

    if latest == 0:
        raise HTTPException(
            status_code=409,
            detail="No event history for this job",
        )

    if after > latest:
        raise HTTPException(
            status_code=422,
            detail="Cursor exceeds latest event",
        )

    session.close()

    return job_id, after


@router.get("/{job_id}/events", response_class=EventSourceResponse)
async def stream_summary_events(
    cursor: Annotated[tuple[uuid.UUID, int], Depends(get_event_cursor)],
) -> AsyncIterator[ServerSentEvent]:

    job_id, after = cursor

    while True:
        rows, finished = await run_in_threadpool(read_batch, job_id, after)

        for row in rows:
            yield ServerSentEvent(id=str(row.seq), event=row.event, data=row.data)

            after = row.seq

            if row.event in TERMINAL_STATUSES:
                return
        if not rows:
            if finished:
                return

            await asyncio.sleep(1)


def lock_job(session: Session, job_id: uuid.UUID) -> SummaryJob:
    job = session.get(SummaryJob, job_id, with_for_update=True, populate_existing=True)
    if job is None:
        raise HTTPException(status_code=404, detail="Summary job not found")
    return job


@router.post("/{job_id}/cancel", response_model=SummaryJobPublic)
def cancel_summary_job(
    summary_job: AccessibleSummaryJob,
    session: SessionDep,
) -> SummaryJobPublic:
    job = lock_job(session, summary_job.id)
    if job.status == "cancelled":
        return SummaryJobPublic.model_validate(job)

    if job.status not in {"pending", "running"}:
        raise HTTPException(status_code=409, detail="Job already finished")

    job.status = "cancelled"
    job.result = None
    job.error = None
    job.updated_at = get_datetime_utc()

    append_event(session, job)

    response = SummaryJobPublic.model_validate(job)

    session.commit()

    return response


@router.post("/{job_id}/retry", response_model=SummaryJobPublic)
def retry_summary_job(
    summary_job: AccessibleSummaryJob,
    session: SessionDep,
    background_tasks: BackgroundTasks,
) -> SummaryJobPublic:
    parent = lock_job(session, summary_job.id)
    if parent.status != "failed":
        raise HTTPException(status_code=409, detail="Only failed jobs can be retried")

    existing = session.exec(
        select(SummaryJob).where(SummaryJob.retry_of_id == parent.id)
    ).one_or_none()
    if existing is not None:
        return SummaryJobPublic.model_validate(existing)

    return enqueue_summary_job(
        session, background_tasks, parent.item_id, retry_of_id=parent.id
    )
