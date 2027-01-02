import logging
import time
import uuid

from fastapi import BackgroundTasks
from sqlmodel import Session

from app.core.db import engine
from app.models import SummaryJob, SummaryJobPublic, get_datetime_utc
from app.summary_events import append_event

logger = logging.getLogger(__name__)


def run_summary_job(job_id: uuid.UUID) -> None:
    with Session(engine) as session, session.begin():
        job = session.get(SummaryJob, job_id, with_for_update=True)

        if job is None or job.status != "pending":
            return

        item = job.item
        if item is None:
            return
        text = item.description or item.title
        full_summary = f"模拟摘要：{text[:80]}"

        job.status = "running"
        job.progress = 10
        job.updated_at = get_datetime_utc()
        append_event(session, job)

    try:
        for progress in (30, 60, 90, 100):
            time.sleep(3)

            with Session(engine) as session, session.begin():
                job = session.get(
                    SummaryJob,
                    job_id,
                    with_for_update=True,
                )

                if job is None or job.status != "running":
                    return

                job.progress = progress
                job.updated_at = get_datetime_utc()

                if progress == 90 and job.item and job.item.title.startswith("[fail]"):
                    raise RuntimeError("Simulated failure")

                end = len(full_summary) * progress // 100
                job.result = full_summary[:end]
                if progress == 100:
                    job.error = None
                    job.status = "success"

                append_event(session, job)
    except Exception:
        logger.exception(
            "Summary job failed: %s",
            job_id,
        )

        with Session(engine) as session, session.begin():
            job = session.get(
                SummaryJob,
                job_id,
                with_for_update=True,
            )

            if job is None or job.status != "running":
                return

            job.status = "failed"
            job.result = None
            job.error = "摘要生成失败，请重新生成。"
            job.updated_at = get_datetime_utc()

            append_event(session, job)


def enqueue_summary_job(
    session: Session,
    background_tasks: BackgroundTasks,
    item_id: uuid.UUID,
    *,
    retry_of_id: uuid.UUID | None = None,
) -> SummaryJobPublic:
    job = SummaryJob(item_id=item_id, retry_of_id=retry_of_id)
    session.add(job)
    session.flush()
    append_event(session, job)
    response = SummaryJobPublic.model_validate(job)
    session.commit()
    background_tasks.add_task(run_summary_job, response.id)
    return response
