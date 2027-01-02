import logging
import time
import uuid

from redis.exceptions import RedisError
from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, col, select

from app.core.db import engine
from app.models import SummaryEvent, SummaryJob
from app.summary_queue import acknowledge, ensure_group, publish_job, read_one
from app.summary_tasks import run_summary_job, save_snapshot

logger = logging.getLogger(__name__)


def process(message_id: str, raw_id: str, *, replay: bool) -> None:
    try:
        job_id = uuid.UUID(raw_id)
    except ValueError:
        logger.warning("Invalid job ID in message=%s", message_id)
        acknowledge(message_id)
        return

    logger.info("Received job=%s message=%s replay=%s", job_id, message_id, replay)
    interrupted = replay and save_snapshot(
        job_id, "failed", error="Worker 中断，请重试。"
    )
    if not interrupted:
        run_summary_job(job_id)

    acknowledge(message_id)
    logger.info("Acknowledged job=%s message=%s", job_id, message_id)


def publish_missed_job() -> None:
    with Session(engine) as session:
        # Jobs created before event tracking have no initial enqueue event.
        statement = (
            select(SummaryJob.id)
            .join(SummaryEvent)
            .where(
                SummaryJob.status == "pending",
                SummaryEvent.seq == 1,
                SummaryEvent.event == "pending",
            )
            .order_by(col(SummaryJob.created_at), col(SummaryJob.id))
            .limit(1)
        )
        job_id = session.exec(statement).first()

    if job_id is not None:
        message_id = publish_job(job_id)
        logger.info("Republished job=%s message=%s", job_id, message_id)


def consume(guard: Connection) -> None:
    ensure_group()
    logger.info("Summary worker ready")
    while message := read_one(replay=True):
        process(*message, replay=True)

    while True:
        guard.execute(text("SELECT 1"))
        guard.commit()
        message = read_one(replay=False)
        if message is None:
            publish_missed_job()
        else:
            process(*message, replay=False)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    with engine.connect() as guard:
        guard.detach()
        acquired = guard.scalar(text("SELECT pg_try_advisory_lock(13001)"))
        guard.commit()
        if not acquired:
            raise SystemExit("摘要 Worker 已在运行")

        while True:
            try:
                consume(guard)
            except (RedisError, SQLAlchemyError) as exc:
                if guard.invalidated:
                    raise
                logger.warning("Retry in 2s: %s", type(exc).__name__)
                time.sleep(2)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.info("Summary worker stopped")
