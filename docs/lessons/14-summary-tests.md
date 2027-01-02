# 第 14 课 · 自动化回归测试

用 3 个 Pytest 用例和 1 个 Playwright 用例覆盖摘要功能。依次复制下方 4 个完整文件，先替换第一个文件，再执行测试。项目原来的 `conftest.py` 会在测试结束时清空所连库中的 Item 和 User。

## 运行和验收

需要项目的 PostgreSQL、Python 虚拟环境、前端依赖和 Chrome。以下命令在项目根目录的 PowerShell 执行。后端用 TestClient 直接调用 FastAPI，模型和 Redis 发布由测试模拟。浏览器测试运行真实 React 页面，拦截 API 请求并返回预设数据。

```powershell
.\.venv\Scripts\python.exe -m pytest -q backend/tests/api/routes/test_summary_jobs.py
.\frontend\node_modules\.bin\playwright.cmd test --config frontend/playwright.summary.config.ts --reporter=list
```

看到 `3 passed` 和 `1 passed` 后再运行一次。关注这四项断言。

- **权限**　另一个已登录的普通用户查询任务，返回 403。
- **超时和重试**　模拟 HTTP 读取超时，原任务进入 failed。连续重试两次得到同一个子任务，子任务成功后父任务仍为 failed。
- **后端续传**　取消任务后用 `after=1` 读取事件，只返回第 2 条 cancelled 事件。
- **浏览器重连**　第一条事件后连接结束，页面自动重连并展示最终摘要。

## 完整文件

### 1. 替换测试数据库配置

`backend/tests/conftest.py`

每次 Pytest 会话创建一个随机 PostgreSQL schema，测试进程只在其中建表和写入数据。API、任务执行器、事件读取和 Worker 各自导入过 `engine`，所以这里逐一切换引用。退出时清理本次创建的 schema。

```python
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
```

### 2. 新增摘要接口测试

`backend/tests/api/routes/test_summary_jobs.py`

`job_url` 负责登录后的建单流程。`monkeypatch` 在每个用例结束后恢复原函数。模拟 Redis 发布后，测试可以直接调用 `run_summary_job`，精确控制模型何时超时和何时成功。

```python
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
```

### 3. 新增独立的 Playwright 配置

`frontend/playwright.summary.config.ts`

优先复用 5173 端口的前端。前端未启动时，Playwright 会调用 `npm run dev` 启动 Vite。这个配置使用本机 Chrome，测试自行提供模拟用户。

```ts
import { defineConfig } from "@playwright/test"

const baseURL = "http://localhost:5173"

export default defineConfig({
  testDir: "./tests",
  testMatch: "summary-reconnect.spec.ts",
  use: { baseURL, channel: "chrome" },
  webServer: {
    command: "npm run dev -- --port 5173 --strictPort",
    url: baseURL,
    reuseExistingServer: true,
    env: { VITE_API_URL: baseURL },
  },
})
```

### 4. 新增浏览器断线恢复测试

`frontend/tests/summary-reconnect.spec.ts`

从 Items 页面打开 Summary History。第一次请求只返回序号 1，随后结束响应。React 读到流提前结束，应带 `after=1` 重连。第二次请求返回序号 2，页面应显示摘要和 100% 进度。

```ts
import { expect, test } from "@playwright/test"

test("摘要事件流中断后从最后收到的序号继续", async ({ page }) => {
  const item = { id: "item-14", title: "Lesson 14", owner_id: "alice" }
  const job = { id: "job-14", item_id: item.id, status: "running", progress: 50 }
  const done = { ...job, status: "success", progress: 100, result: "恢复成功" }
  const jobPath = `/api/v1/summary-jobs/${job.id}`
  const cursors: string[] = []

  await page.addInitScript(() => localStorage.setItem("access_token", "test"))
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url())
    switch (url.pathname) {
      case "/api/v1/users/me":
        return route.fulfill({
          json: { id: "alice", email: "alice@example.com", is_superuser: false },
        })
      case "/api/v1/items/":
        return route.fulfill({ json: { data: [item], count: 1 } })
      case `/api/v1/items/${item.id}/summary-jobs`:
        return route.fulfill({ json: { data: [job], count: 1 } })
      case jobPath:
        return route.fulfill({ json: done })
      case `${jobPath}/events`: {
        const after = url.searchParams.get("after")
        if (after !== "0" && after !== "1") return route.abort()
        cursors.push(after)
        const snapshot = after === "0" ? job : done
        const seq = after === "0" ? 1 : 2
        // End the first response before the job reaches a terminal state.
        return route.fulfill({
          contentType: "text/event-stream",
          body: `id: ${seq}\nevent: ${snapshot.status}\ndata: ${JSON.stringify(snapshot)}\n\n`,
        })
      }
      default:
        return route.abort()
    }
  })

  await page.goto("/items")
  const row = page.getByRole("row").filter({ hasText: item.title })
  await row.getByRole("button").last().click()
  await page.getByRole("menuitem", { name: "Summary History" }).click()
  await page.getByRole("button", { name: /job-14/ }).click()

  const dialog = page.getByRole("dialog")
  await expect(dialog.getByText("Reconnecting…")).toBeVisible()
  await expect(dialog.getByText("恢复成功")).toBeVisible()
  await expect(dialog.getByRole("progressbar")).toHaveAttribute("value", "100")
  expect(cursors).toContain("0")
  expect(cursors[cursors.length - 1]).toBe("1")
})
```
