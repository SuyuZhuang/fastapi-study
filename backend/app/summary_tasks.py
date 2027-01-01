import logging
import time
import uuid

from sqlmodel import Session

from app.core.db import engine
from app.models import SummaryJob, get_datetime_utc
from app.summary_events import append_event

logger = logging.getLogger(__name__)


def run_summary_job(job_id: uuid.UUID) -> None:
    with Session(engine) as session, session.begin():
        job = session.get(SummaryJob, job_id, with_for_update=True)

        if job is None or job.status != "pending":
            return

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

                if progress == 100:
                    item = job.item

                    if item is None:
                        raise RuntimeError("Item missing")

                    text = item.description or item.title

                    job.result = f"模拟摘要：{text[:80]}"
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
