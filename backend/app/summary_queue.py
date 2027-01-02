import uuid
from typing import cast

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import ResponseError
from redis.retry import Retry

from app.core.config import settings

STREAM = "summary:jobs"
GROUP = "summary-workers"
CONSUMER = "local-1"

client = Redis.from_url(
    settings.SUMMARY_REDIS_URL,
    decode_responses=True,
    protocol=2,
    socket_connect_timeout=1,
    socket_timeout=5,
    retry=Retry(NoBackoff(), 0),
)


def publish_job(job_id: uuid.UUID) -> str:
    message_id = client.xadd(STREAM, {"job_id": str(job_id)})
    return str(message_id)


def ensure_group() -> None:
    try:
        client.xgroup_create(STREAM, GROUP, id="0-0", mkstream=True)
    except ResponseError as exc:
        if not str(exc).startswith("BUSYGROUP"):
            raise


type Batch = list[tuple[str, list[tuple[str, dict[str, str]]]]]


def read_one(*, replay: bool) -> tuple[str, str] | None:
    cursor = "0-0" if replay else ">"
    reply = client.xreadgroup(
        GROUP,
        CONSUMER,
        {STREAM: cursor},
        count=1,
        block=None if replay else 2000,
    )
    batch = cast(Batch, reply)
    if not batch or not batch[0][1]:
        return None
    message_id, fields = batch[0][1][0]
    return message_id, fields.get("job_id", "")


def acknowledge(message_id: str) -> None:
    client.xack(STREAM, GROUP, message_id)
