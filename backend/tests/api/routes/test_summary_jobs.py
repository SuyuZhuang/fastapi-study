import uuid
from collections.abc import Iterator
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import HttpUrl, SecretStr
from sqlmodel import Session

from app import summary_tasks
from app.core.config import settings
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import random_email

API = settings.API_V1_STR


@pytest.fixture
def owner(
    client: TestClient,
    normal_user_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> TestClient:
    monkeypatch.setattr(summary_tasks, "publish_job", Mock(return_value="1-0"))
    monkeypatch.setitem(
        client.headers, "Authorization", normal_user_token_headers["Authorization"]
    )
    return client


@pytest.fixture
def job_url(owner: TestClient) -> str:
    item = owner.post(f"{API}/items/", json={"title": "Lesson 14"})
    assert item.status_code == 200
    response = owner.post(f"{API}/items/{item.json()['id']}/summary-jobs")
    assert response.status_code == 201
    job = response.json()
    assert job["status"] == "pending"
    return f"{API}/summary-jobs/{job['id']}"


def test_other_user_cannot_read(client: TestClient, db: Session, job_url: str) -> None:
    other = authentication_token_from_email(client=client, email=random_email(), db=db)
    response = client.get(job_url, headers=other)
    assert response.status_code == 403
    assert response.json()["detail"] == "Not enough permissions"


def test_timeout_and_retry(
    owner: TestClient, job_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        settings, "SUMMARY_ENDPOINT", HttpUrl("https://model.invalid/v1")
    )
    monkeypatch.setattr(settings, "SUMMARY_API_KEY", SecretStr("test-key"))
    monkeypatch.setattr(settings, "SUMMARY_MODEL", "test-model")

    parent_id = owner.get(job_url).json()["id"]
    with monkeypatch.context() as patch:
        patch.setattr(httpx, "stream", Mock(side_effect=httpx.ReadTimeout("timeout")))
        summary_tasks.run_summary_job(uuid.UUID(parent_id))

    parent = owner.get(job_url).json()
    assert parent["status"] == "failed"
    assert "超时" in parent["error"]

    retry = owner.post(f"{job_url}/retry")
    assert retry.status_code == 200
    child = retry.json()
    assert child["id"] != parent_id
    assert child["retry_of_id"] == parent_id
    assert child["status"] == "pending"
    assert owner.post(f"{job_url}/retry").json()["id"] == child["id"]

    def successful_model(text: str) -> Iterator[str]:
        assert "Lesson 14" in text
        yield "OK"

    monkeypatch.setattr(summary_tasks, "stream_summary", successful_model)
    summary_tasks.run_summary_job(uuid.UUID(child["id"]))
    saved = owner.get(f"{API}/summary-jobs/{child['id']}").json()
    assert saved["status"] == "success"
    assert saved["progress"] == 100
    assert saved["result"] == "OK"
    assert owner.get(job_url).json()["status"] == "failed"


def test_resume_after_first_event(owner: TestClient, job_url: str) -> None:
    cancelled = owner.post(f"{job_url}/cancel")
    assert cancelled.json()["status"] == "cancelled"
    response = owner.get(f"{job_url}/events?after=1")
    assert response.status_code == 200
    lines = response.text.splitlines()
    assert [line for line in lines if line.startswith("id:")] == ["id: 2"]
    assert "event: cancelled" in lines
