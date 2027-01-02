import uuid
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.schema import CreateSchema, DropSchema
from sqlmodel import Session, SQLModel, create_engine

from app import summary_events, summary_tasks, summary_worker
from app.api import deps
from app.core import db as database
from app.core.config import settings
from app.main import app
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import get_superuser_token_headers


@pytest.fixture(scope="session", autouse=True)
def db() -> Generator[Session]:
    schema = f"test_{uuid.uuid4().hex}"
    admin = database.engine
    isolated = create_engine(
        admin.url,
        connect_args={"options": f"-csearch_path={schema}"},
    )
    with admin.begin() as conn:
        conn.execute(CreateSchema(schema))

    try:
        with isolated.connect() as conn:
            assert conn.scalar(text("SELECT current_schema()")) == schema
        SQLModel.metadata.create_all(isolated)

        # These modules hold their own references to the database engine.
        with pytest.MonkeyPatch.context() as patch:
            for module in (
                database,
                deps,
                summary_tasks,
                summary_events,
                summary_worker,
            ):
                patch.setattr(module, "engine", isolated)

            with Session(isolated) as session:
                database.init_db(session)
                yield session
    finally:
        isolated.dispose()
        with admin.begin() as conn:
            conn.execute(DropSchema(schema, cascade=True))


@pytest.fixture(scope="module")
def client() -> Generator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def superuser_token_headers(client: TestClient) -> dict[str, str]:
    return get_superuser_token_headers(client)


@pytest.fixture(scope="module")
def normal_user_token_headers(client: TestClient, db: Session) -> dict[str, str]:
    return authentication_token_from_email(
        client=client, email=settings.EMAIL_TEST_USER, db=db
    )
