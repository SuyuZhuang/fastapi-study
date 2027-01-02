import uuid

from sqlmodel import Session, col, func, select

from app.core.db import engine
from app.models import SummaryEvent, SummaryJob, SummaryJobPublic

TERMINAL_STATUSES = frozenset({"success", "failed", "cancelled"})


def latest_seq(session: Session, job_id: uuid.UUID) -> int:
    statement = select(func.max(SummaryEvent.seq)).where(SummaryEvent.job_id == job_id)

    return session.exec(statement).one() or 0


def append_event(
    session: Session,
    job: SummaryJob,
) -> None:
    seq = latest_seq(session, job.id) + 1

    snapshot = SummaryJobPublic.model_validate(job).model_dump(mode="json")

    session.add(SummaryEvent(job_id=job.id, seq=seq, event=job.status, data=snapshot))


def read_batch(job_id: uuid.UUID, after: int) -> tuple[list[SummaryEvent], bool]:
    with Session(engine) as session:
        job = session.get(SummaryJob, job_id)

        if job is None:
            return [], True

        finished = job.status in TERMINAL_STATUSES

        statement = (
            select(SummaryEvent)
            .where(
                SummaryEvent.job_id == job_id,
                SummaryEvent.seq > after,
            )
            .order_by(col(SummaryEvent.seq).asc())
            .limit(50)
        )

        return list(session.exec(statement).all()), finished
