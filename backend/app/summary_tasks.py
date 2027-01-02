import logging
import time
import uuid
from contextlib import closing
from typing import Literal

from redis.exceptions import RedisError
from sqlmodel import Session

from app.core.db import engine
from app.models import SummaryJob, SummaryJobPublic, get_datetime_utc
from app.summary_events import append_event
from app.summary_model import SummaryError, stream_summary
from app.summary_queue import publish_job

logger = logging.getLogger(__name__)


def save_snapshot(
    job_id: uuid.UUID,
    status: Literal["running", "success", "failed"],
    *,
    result: str | None = None,
    error: str | None = None,
) -> bool:
    with Session(engine) as session, session.begin():
        job = session.get(SummaryJob, job_id, with_for_update=True)
        if job is None or job.status != "running":
            return False

        job.status = status
        if status == "running":
            job.progress = 50
        elif status == "success":
            job.progress = 100
        job.result = result
        job.error = error
        job.updated_at = get_datetime_utc()
        append_event(session, job)
        return True


def run_summary_job(job_id: uuid.UUID) -> None:
    with Session(engine) as session, session.begin():
        job = session.get(SummaryJob, job_id, with_for_update=True)
        if job is None or job.status != "pending":
            return
        item = job.item
        if item is None:
            return
        text = f"标题：{item.title}\n正文：{item.description or ''}"
        job.status = "running"
        job.progress = 10
        job.updated_at = get_datetime_utc()
        append_event(session, job)

    result = ""
    last_saved: float | None = None
    try:
        with closing(stream_summary(text)) as chunks:
            for piece in chunks:
                result += piece
                now = time.monotonic()
                if last_saved is None or now - last_saved >= 0.5:
                    if not save_snapshot(job_id, "running", result=result):
                        return
                    last_saved = now

        if not result.strip():
            raise SummaryError("模型返回了空摘要，请重试。")
        save_snapshot(job_id, "success", result=result)
    except SummaryError as exc:
        save_snapshot(job_id, "failed", error=str(exc))
    except Exception as exc:
        logger.error("Summary job %s failed: %s", job_id, type(exc).__name__)
        save_snapshot(job_id, "failed", error="摘要生成失败，请重新生成。")


def enqueue_summary_job(
    session: Session,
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

    try:
        message_id = publish_job(response.id)
    except RedisError:
        logger.warning("Publish deferred job=%s", response.id)
    else:
        logger.info(
            "Published job=%s message=%s",
            response.id,
            message_id,
        )

    return response
