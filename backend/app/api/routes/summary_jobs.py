import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app.api.deps import AccessibleSummaryJob, SessionDep
from app.models import SummaryJobPublic
from app.summary_events import latest_seq, read_batch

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

            if row.event in {"success", "failed"}:
                return
        if not rows:
            if finished:
                return

            await asyncio.sleep(1)
