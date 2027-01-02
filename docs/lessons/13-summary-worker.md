# 第 13 课 · 将耗时工作交给独立 Worker

[课程大纲](../../COURSE.md) · [上一课 · 用真实大模型生成单条摘要](12-llm-summary.md)

这节课要亲手做一个实验。关着 Worker，点击 Generate Summary，看到任务停在 pending。重启 FastAPI，任务还在等待。启动另一个 Python 进程后，同一个任务才开始生成摘要。

按顺序做，每次看到「检查」先核对输出。第 1～3 步练习 Redis，第 4～7 步写 Python 队列，第 8～10 步接入项目，第 11～14 步运行和排错。新文件的代码按出现顺序拼接，函数之间留两行空行。每段都是最终代码的一部分。

## 第 1 步 · 找出当前是谁在执行任务

打开 [summary_tasks.py](../../backend/app/summary_tasks.py)，定位到最后的 `enqueue_summary_job`，依次找到这三行。

```python
session.commit()
background_tasks.add_task(run_summary_job, response.id)
return response
```

第一行把任务和第一条事件提交到 PostgreSQL。第二行把函数及参数登记在本次响应的后台任务中。FastAPI 发完响应后，由 API 进程执行这段工作。假设进程刚提交完就退出，数据库里有一条 pending，进程内登记的函数调用随进程消失。

本课把第二行拆成两个动作。API 往 Redis 写入 `job_id`，另一个 Python 进程取到它后调用 `run_summary_job(job_id)`。后者就是 Worker。对应到 Java，可以先把它理解成一个单独启动、循环收消息的消费者。

先在 PowerShell 窗口 A 进入项目根目录。以下所有窗口都从这里开始。

```powershell
cd D:\study\fastapi_learn\fastapi-study
rg -n 'enqueue_summary_job|background_tasks.add_task' backend/app
```

**检查**　找到普通创建、失败重试两个调用点，以及任务注册的位置。后面要一起改这三个地方。现在先停掉旧的 FastAPI 开发进程，避免改到一半时自动重载。

## 第 2 步 · 给项目启动专用 Redis

打开根目录的 [compose.override.yml](../../compose.override.yml)。第一行已有 `services:`。在 `db:` 上方插入下面这一块，`redis:` 前面两个空格，与 `db:` 对齐。

```yaml
  redis:
    image: redis:7
    command: ["redis-server", "--appendonly", "yes"]
    ports:
      - "127.0.0.1:6380:6379"
    volumes:
      - summary-redis-data:/data
```

再滚动到文件末尾，另起一行，顶格写下面两行。这里声明刚才引用的命名卷。

```yaml
volumes:
  summary-redis-data:
```

你的电脑上 `6379` 已有另一个项目在用。本课从 Windows 访问 `127.0.0.1:6380`，Docker 转发到容器内部的 `6379`。`--appendonly yes` 让 Redis 把写入追加到磁盘，命名卷保存数据。

在窗口 A 一次执行一条命令。

```powershell
docker compose config --services
docker compose up -d redis
docker compose ps redis
docker compose exec -T redis redis-cli PING
```

**检查**　第一条输出里有 `redis`，第三条能看到端口映射，最后一条返回 `PONG`。若提示缺少卷，检查末尾的 `volumes:` 是否与 `services:` 对齐。若提示找不到 redis 服务，检查当前目录和 `redis:` 的缩进。

## 第 3 步 · 用命令行走一遍消息的生命周期

先用独立练习流 `lesson13:demo`。窗口 A 保持在根目录。每次执行一条，观察结果。

### 3.1 建一个消费组

```powershell
docker compose exec -T redis redis-cli XGROUP CREATE lesson13:demo learners 0-0 MKSTREAM
```

`lesson13:demo` 是消息流的名字，`learners` 是消费组。`0-0` 让组从开头读，`MKSTREAM` 让 Redis 在流缺失时创建它。第一次返回 `OK`。重复练习时若看到 `BUSYGROUP`，说明这个组已存在，直接做下一步。

### 3.2 发一条消息

```powershell
$demoId = docker compose exec -T redis redis-cli --raw XADD lesson13:demo '*' job_id demo-001
$demoId
```

`*` 表示让 Redis 分配消息 ID。请看输出，类似 `1798887638879-0`。消息正文里只有一对字段 `job_id=demo-001`。两者的作用不同，后面你会用到。

### 3.3 领取消息

```powershell
docker compose exec -T redis redis-cli --raw XREADGROUP GROUP learners student-1 COUNT 1 STREAMS lesson13:demo '>'
```

`student-1` 是组内的消费者名字，`COUNT 1` 表示一次最多收一条。`>` 要求 Redis 给这个组分配一条新消息。注意保留单引号。

**检查**　你应当看见流名、消息 ID、`job_id` 和 `demo-001`。如果上一次练习中途停止，请用本次实际读到的消息 ID 赋给 `$demoId`。

### 3.4 模拟处理到一半退出

```powershell
docker compose exec -T redis redis-cli XPENDING lesson13:demo learners
docker compose exec -T redis redis-cli --raw XREADGROUP GROUP learners student-1 COUNT 1 STREAMS lesson13:demo 0-0
```

第一次练习时第一条命令的首行是 `1`，表示已经领取、等待确认的消息有一条。第二条把游标换为 `0-0`，能重新读到这个消费者自己尚未确认的消息。想象 Worker 关掉再启动，它就能通过这条命令找回上次的工作。

### 3.5 确认处理完成

```powershell
docker compose exec -T redis redis-cli XACK lesson13:demo learners $demoId
docker compose exec -T redis redis-cli XPENDING lesson13:demo learners
docker compose exec -T redis redis-cli XRANGE lesson13:demo - +
```

**检查**　首次确认返回 `1`，未确认数回到 `0`，最后仍然能看见原消息。`XACK` 从消费组的待确认列表移除那条记录。Stream 本身仍保留消息。

现在区分三个 ID。

| 名称 | 由谁生成 | 传给谁 |
| --- | --- | --- |
| `job_id` | 应用创建任务时生成 | `run_summary_job` 查任务 |
| `message_id` | Redis 每次 XADD 生成 | `XACK` 确认这次投递 |
| `seq` | 第 8 课的 `append_event` | 浏览器断线后继续读 SSE |

同一个任务投递两次，会有两个消息 ID。浏览器仍然沿用同一个任务的事件序号。

## 第 4 步 · 安装 Python 客户端并配置地址

在窗口 A 的项目根目录执行。

```powershell
uv add --package app "redis>=7,<8"
git status --short
```

这里的 `app` 是 [backend/pyproject.toml](../../backend/pyproject.toml) 中的项目名。查看它的 `dependencies` 和根目录的 [uv.lock](../../uv.lock)。前者声明依赖，后者记录解析出的版本。

打开 [config.py](../../backend/app/core/config.py)，找到 `class Settings` 中的 `SUMMARY_ENDPOINT`，在它正上方加一行。

```python
    SUMMARY_REDIS_URL: str = "redis://127.0.0.1:6380/0"
```

末尾的 `/0` 表示 Redis 逻辑库 0。在文件顶部加上 `from pathlib import Path`，再把 `SettingsConfigDict` 里的 `env_file` 改成下面这一行。

```python
        env_file=Path(__file__).resolve().parents[3] / ".env",
```

从 `config.py` 向上依次是 `core`、`app`、`backend` 和项目根目录。这样从 IDE 或不同目录启动时都会读取项目根目录的 `.env`。原来的 `../.env` 会随进程的工作目录变化。

现在新开窗口 B，进入后端目录。第 4～10 步的 Python 命令都在 B 中执行。

```powershell
cd D:\study\fastapi_learn\fastapi-study\backend
..\.venv\Scripts\python.exe -c "import redis; print(redis.__version__)"
..\.venv\Scripts\python.exe -c "from app.core.config import settings; from redis import Redis; print(Redis.from_url(settings.SUMMARY_REDIS_URL).ping())"
```

**检查**　第一条 Python 命令显示 7.x，第二条显示 `True`。第 2 步的 PONG 验证了容器内部，这次还验证了 Windows 的端口映射和 Python 配置。

## 第 5 步 · 从 Python 发送一条任务消息

### 5.1 先写客户端

新建 `backend/app/summary_queue.py`，从第一行写起。

```python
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
```

`STREAM` 是正式摘要队列，和刚才的练习流分开。`decode_responses=True` 让客户端返回字符串。`protocol=2` 固定下面要拆解的返回结构。连接最多等 1 秒，网络读取最多等 5 秒。本课明确关闭客户端内部重试，稍后我们自己处理失败。

窗口 B 验证模块能被导入。

```powershell
..\.venv\Scripts\python.exe -c "from app.summary_queue import client; print(client.ping())"
```

### 5.2 追加发送函数

回到同一个文件，在客户端下面写。

```python
def publish_job(job_id: uuid.UUID) -> str:
    message_id = client.xadd(STREAM, {"job_id": str(job_id)})
    return str(message_id)
```

这就是第 3.2 步的 `XADD`。UUID 转成字符串，Redis 返回消息 ID。笔记正文、密钥和数据库 Session 都留在各自进程内。

在窗口 B 生成一个随机的测试 UUID，只写入队列。记下最后一行的两个值。

```powershell
..\.venv\Scripts\python.exe -c "import uuid; from app.summary_queue import publish_job; j=uuid.uuid4(); print(j, publish_job(j))"
```

回窗口 A 查看最新一条消息。

```powershell
docker compose exec -T redis redis-cli XREVRANGE summary:jobs + - COUNT 1
```

**检查**　窗口 A 和 B 中的 UUID 相同。你刚才只调用了 `publish_job`，数据库里还没有创建对应任务。第 7 步会手动确认这条测试消息。

## 第 6 步 · 用 Python 领取刚才那条消息

### 6.1 创建消费组

继续在 `summary_queue.py` 末尾追加。

```python
def ensure_group() -> None:
    try:
        client.xgroup_create(STREAM, GROUP, id="0-0", mkstream=True)
    except ResponseError as exc:
        if not str(exc).startswith("BUSYGROUP"):
            raise
```

第 5 步先发了消息，这一步才建组。所以从 `0-0` 开始，之前写入的任务也能读到。只忽略「组已存在」这一种错误，其他异常原样抛出。

在窗口 B 连续调用两次。

```powershell
..\.venv\Scripts\python.exe -c "from app.summary_queue import ensure_group; ensure_group(); ensure_group(); print('group ready')"
```

**检查**　打印 `group ready`。在窗口 A 执行 `docker compose exec -T redis redis-cli XINFO GROUPS summary:jobs`，找到 `summary-workers`。

### 6.2 先观察原始返回值

窗口 B 执行下面这段 PowerShell。开始标记 `@'` 和结束标记 `'@` 各放在自己所在行的开头。

```powershell
@'
from app.summary_queue import CONSUMER, GROUP, STREAM, client

reply = client.xreadgroup(GROUP, CONSUMER, {STREAM: ">"}, count=1)
print(reply)
'@ | ..\.venv\Scripts\python.exe -
```

第一次看见的结构类似下面这样。这里的 ID 是示意值。

```text
[['summary:jobs', [('1798887638879-0', {'job_id': '一个 UUID'})]]]
```

先拿第一条流 `reply[0]`，再拿这条流的消息列表 `reply[0][1]`，最后拿第一条消息 `reply[0][1][0]`。它能拆成消息 ID 和字段字典。刚才已经领取了消息，接下来用 `0-0` 读回它。

### 6.3 再把读取动作封装成函数

继续在 `summary_queue.py` 末尾追加。

```python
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
```

`cast` 给类型检查器补充当前同步客户端的返回类型。这里有两种空结果，等待新消息超时可能得到空列表，回放时可能得到带流名的空消息列表。先判断再取下标。

`replay=True` 表示查本消费者的未确认消息，`replay=False` 表示等新消息。`block=2000` 的单位是毫秒，小于客户端的 5 秒读取超时。

```powershell
..\.venv\Scripts\python.exe -c "from app.summary_queue import read_one; print(read_one(replay=True))"
```

**检查**　得到二元组 `(消息 ID, 任务 UUID)`。如果得到 `None`，先核对第 6.2 步有无成功领取，以及 `CONSUMER` 是否一致。

## 第 7 步 · 让 Python 确认消息

在 `summary_queue.py` 末尾写最后一个函数。

```python
def acknowledge(message_id: str) -> None:
    client.xack(STREAM, GROUP, message_id)
```

窗口 B 执行。这里只确认第 5 步随机生成的练习消息。先把占位文字换成当时的 UUID。

```powershell
@'
from app.summary_queue import acknowledge, read_one

message = read_one(replay=True)
assert message is not None
message_id, job_id = message
assert job_id == "替换成第 5 步的 UUID"
acknowledge(message_id)
print(read_one(replay=True))
'@ | ..\.venv\Scripts\python.exe -
```

**检查**　打印 `None`。到这里，你已经用 Python 完成了发送、领取、回放和确认。下一步才接入真实的摘要任务。

## 第 8 步 · 把创建和重试两个入口接到队列

本步从被调用的函数开始改，然后依次改它的两个调用者。三个文件全部保存后再启动 API。

### 8.1 修改任务创建函数

打开 [summary_tasks.py](../../backend/app/summary_tasks.py)。找到 `from fastapi import BackgroundTasks`，把这一行替换为下面的导入。

```python
from redis.exceptions import RedisError
```

找到 `from app.summary_model import SummaryError, stream_summary`，紧跟着它加一行。

```python
from app.summary_queue import publish_job
```

滚到文件最下方。从 `def enqueue_summary_job(` 到文件结尾，替换为下面这个函数。

```python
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
        logger.info("Published job=%s message=%s", response.id, message_id)
    return response
```

把光标停在 `session.commit()`。如果先发消息，Worker 有可能比数据库提交更快，按 ID 查不到任务。先提交能保证 Worker 看得到它。

再看下面的 `except RedisError`。万一 PostgreSQL 已经提交，Redis 突然断开，API 仍然返回刚创建的任务 ID。用户可以从历史看到 pending。第 10.3 步会给 Worker 增加补发逻辑。

### 8.2 修改普通创建接口

打开 [items.py](../../backend/app/api/routes/items.py)，把 FastAPI 导入改为下面这一行。

```python
from fastapi import APIRouter, HTTPException, Query
```

搜索 `def create_summary_job(`。保留它上面的装饰器，替换这个函数，结束位置是下一个 `@router.get` 之前。

```python
def create_summary_job(
    session: SessionDep,
    current_user: CurrentUser,
    item_id: uuid.UUID,
) -> SummaryJobPublic:
    item = session.get(Item, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    check_item_access(item, current_user)
    return enqueue_summary_job(session, item_id)
```

请核对形参和最后一行，原来传递 `background_tasks` 的两个位置都已经去掉。

### 8.3 修改失败重试接口

打开 [summary_jobs.py](../../backend/app/api/routes/summary_jobs.py)，把 FastAPI 导入改为下面这一行。

```python
from fastapi import APIRouter, Depends, HTTPException, Query
```

找到末尾的 `def retry_summary_job(`。保留装饰器，函数改成下面这样。

```python
def retry_summary_job(
    summary_job: AccessibleSummaryJob,
    session: SessionDep,
) -> SummaryJobPublic:
    parent = lock_job(session, summary_job.id)
    if parent.status != "failed":
        raise HTTPException(status_code=409, detail="Only failed jobs can be retried")

    existing = session.exec(
        select(SummaryJob).where(SummaryJob.retry_of_id == parent.id)
    ).one_or_none()
    if existing is not None:
        return SummaryJobPublic.model_validate(existing)

    return enqueue_summary_job(session, parent.item_id, retry_of_id=parent.id)
```

父任务行锁和已有子任务检查仍在这里。用户重复点击 Retry job 时，会拿到相同子任务。主动点击 Generate Summary 则会创建新 ID。

在窗口 B 执行。

```powershell
rg -n 'BackgroundTasks|background_tasks|enqueue_summary_job\(' app/summary_tasks.py app/api/routes/items.py app/api/routes/summary_jobs.py
..\.venv\Scripts\python.exe -c "from app.main import app; print(app.title)"
```

**检查**　第一条只匹配一个函数定义和两个调用，第二条打印项目标题。若提示找不到模块，先确认窗口 B 的当前位置是 `backend`，然后检查文件名和导入。

## 第 9 步 · 在 Worker 还没启动时创建第一条任务

窗口 A 在项目根目录执行以下命令，启动本地数据库和前端。

```powershell
docker compose up -d db mailpit redis
cd frontend
npm run dev
```

窗口 B 在 `backend` 启动 API。

```powershell
..\.venv\Scripts\fastapi.exe dev
```

新开窗口 C，在项目根目录执行 Redis 查询。现在先从浏览器登录，选一条测试笔记，点击 Generate Summary 并确认，再从同一行菜单打开 Summary Details。记下任务 UUID，可从 Network 的 POST 响应中复制 `id`。

```powershell
docker compose exec -T redis redis-cli XREVRANGE summary:jobs + - COUNT 1
docker compose exec -T redis redis-cli XINFO GROUPS summary:jobs
docker compose exec -T redis redis-cli XPENDING summary:jobs summary-workers
```

**检查**　页面应当停在 pending 0%。窗口 B 的 `Published job=... message=...` 和窗口 C 最新消息里的两个 ID 一致。若刚完成前面的练习且只创建一条任务，消费组的 `lag` 为 1，`XPENDING` 首行却是 0。

这个差别是本课的第一个验收点。PostgreSQL 的 pending 表示业务任务等待执行。Redis 的 XPENDING 统计已经交给消费者、尚未收到确认的消息。此时 Worker 还没启动，消息还在等分配。

现在在窗口 B 按 Ctrl+C，再执行同一条启动命令。从 Summary History 打开刚才的任务，检查 UUID 和状态。若已经生成摘要，重新检查第 8 步的三个文件，以及是否有旧后端仍在接收请求。

## 第 10 步 · 从第一行开始写独立 Worker

### 10.1 写导入

新建 `backend/app/summary_worker.py`。先写下这些导入。

```python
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
```

`run_summary_job` 是第 12 课负责领取任务、请求模型、写入快照和终态的函数。现在由这个独立进程调用它。

### 10.2 写处理一条消息的函数

继续在下方追加。

```python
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
```

第一次阅读先代入 `replay=False`。通过 UUID 校验后，`interrupted` 为 False，执行 `run_summary_job`，返回后才调用 `acknowledge`。在 IDE 中给这两行各打一个断点。

再代入 `replay=True`。上次进程在确认之前退出，新的进程可能遇到三种情况。

| 重启时数据库状态 | 代码如何处理 |
| --- | --- |
| pending | `save_snapshot` 的 running 检查返回 False，正常领取并生成 |
| running | 上一次生成被中断，写入一次 failed 事件，用户可以点 Retry job |
| success、failed、cancelled 或任务已删除 | 两个函数的状态检查都会阻止重复生成，最后确认消息 |

打开 `summary_tasks.py`，对照 `save_snapshot` 和 `run_summary_job` 开头的两个状态判断。第 11 课的行锁在这里承担了重复投递时的保护。

模型超时已经写入 failed，表示这次业务处理有了确定结果，可以确认消息。若数据库异常导致函数抛错，执行流程到不了 `acknowledge`，消息留给下次回放。格式错误的 UUID 无法定位任务，记录消息 ID 后确认，避免反复卡住队列。

### 10.3 补发提交后漏掉的消息

回到 `summary_worker.py`，在 `process` 下面写。

```python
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
```

第 8 步在同一事务里保存任务和第 1 条 pending 事件。即使 Redis 发布失败，这条事件也在。补发时关联事件表，从具有这条初始事件且仍在 pending 的任务里选最早的一个。这样会跳过早期课程里没有事件的旧记录。

查询只选 ID。离开 `with Session` 后再调用 Redis。排序的第二项用 UUID 打破创建时间相同的情况。`col(...)` 让类型检查器把这些 SQLModel 属性当成 SQL 列。

这里利用了第 8 步提交的持久记录。在本地低流量实验里，队列空闲时检查一次漏发。若 API 恰好也在发布，可能出现两条消息，两条都带同一个任务 ID。第 12 步会主动制造这种情况。持续有新消息时，补发要等到队列出现空闲窗口。

### 10.4 写消费循环

在文件末尾继续写。

```python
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
```

按执行顺序阅读四件事。

1. 创建消费组。重复启动时允许组已经存在。
2. `while message := read_one(replay=True)` 每轮先取值再判断。读到二元组就处理，读到 `None` 就结束回放。`process(*message, replay=True)` 会把二元组拆成前两个位置参数。
3. `guard` 是第 10.5 步会建立的数据库连接。每次等待新消息前检查它是否可用，随后提交这个检查产生的短事务。
4. 每次最多等 2 秒取新消息。读到消息执行 `process`，空闲时运行补发查询。

### 10.5 写进程入口

最后把下面两段一起写到文件末尾。

```python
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
```

为什么要有 `guard`？本课把消费者固定为 `local-1`，重启时会把这个名字之前领取的 running 任务判为中断。如果你同时开两个同名 Worker，第二个进程可能接手第一个正在处理的消息。因此本地练习限定一个活跃 Worker。

`pg_try_advisory_lock(13001)` 向 PostgreSQL 申请一个会话级锁，数字是本项目为这项练习选的锁编号。申请失败就退出。`guard.commit()` 结束事务，会话锁持续到连接关闭。`guard.detach()` 让这个专用连接在退出上下文时实际关闭，避免带锁回到连接池。代价是运行期间额外占用一个数据库连接。模型调用使用第 12 课自己的短事务。

Redis 断开时，外层循环等 2 秒，重新建组并优先回放。若守护连接已经失效，进程退出，修复连接后重新启动。这个单机练习依赖同一个数据库和稳定的会话。将来扩展到多个并发 Worker 时，需要分别设计消费者身份和接管条件。

`if __name__ == "__main__"` 相当于启动入口。导入模块只定义函数，`python -m app.summary_worker` 才会执行 `main()`。

## 第 11 步 · 启动模拟模型和 Worker

前面 A 是前端，B 是 API，C 用于查 Redis。再开两个 PowerShell 窗口。

**窗口 D**　启动第 12 课的 [模拟模型](../../backend/lesson12_mock.py)。

```powershell
cd D:\study\fastapi_learn\fastapi-study\backend
..\.venv\Scripts\python.exe -m uvicorn lesson12_mock:app --host 127.0.0.1 --port 8012
```

**窗口 E**　模拟模型启动后，在 VS Code 的「运行和调试」中选择 [Summary Worker（本地模拟模型）](../../.vscode/launch.json)，按 Ctrl+F5 运行。需要断点时用 F5。

也可以用下面的 PowerShell 命令启动同一个 Worker。两种方式选一种。本课由 Worker 访问模型，所以要在启动它的进程中设置本机模拟地址。

```powershell
cd D:\study\fastapi_learn\fastapi-study\backend
$env:SUMMARY_ENDPOINT = "http://127.0.0.1:8012/chat/completions"
$env:SUMMARY_API_KEY = "local-demo"
$env:SUMMARY_MODEL = "qwen-plus"
$env:SUMMARY_READ_TIMEOUT = "3"
..\.venv\Scripts\python.exe -m app.summary_worker
```

**检查**　E 先打印 `Summary worker ready`，接着是 `Received job=... message=... replay=False`。D 收到一次 POST。大约 3 秒后 E 打印 `Acknowledged`。在历史里打开第 9 步的同一 UUID，看到 success 100%，结果包含「10 个工作日」。

窗口 C 再执行。

```powershell
docker compose exec -T redis redis-cli XPENDING summary:jobs summary-workers
```

应当回到 0。如果 Worker 已收到消息但模型窗口没有请求，先检查 E 中的模型配置、任务当前状态和两个进程连接的数据库。

## 第 12 步 · 给同一个 UUID 投递两次

在数据库客户端先查一次下面的 SQL。把 UUID 替换成第 9 步创建的成功任务 ID。

```sql
SELECT seq, event, data ->> 'progress' AS progress, data ->> 'result' AS result
FROM summary_event
WHERE job_id = '替换成成功任务 UUID'
ORDER BY seq;
```

记下行数和最后一个 seq。在窗口 C 执行。

```powershell
$jobId = Read-Host "刚才成功的任务 UUID"
docker compose exec -T redis redis-cli XADD summary:jobs '*' job_id $jobId
docker compose exec -T redis redis-cli XADD summary:jobs '*' job_id $jobId
```

**检查**　窗口 E 收到两条不同消息，业务 UUID 相同。窗口 D 的调用次数没有增加。重新运行 SQL，行数、最后一个 seq 和摘要相同。原因是 `run_summary_job` 在行锁内只允许 pending 进入 running。

## 第 13 步 · 分别练习取消、重试和异常退出

一次只做一个实验。每次停止 E 后，在同一个窗口运行 `..\.venv\Scripts\python.exe -m app.summary_worker` 即可重新启动。重新打开窗口时要先设置第 11 步的四个模拟环境变量。

| 实验 | 手写代码后的操作 | 检查结果 |
| --- | --- | --- |
| 等待中取消 | 空闲时停止 E，创建任务，打开详情取消，再启动 E | 任务仍为 cancelled，D 没有对应请求 |
| 生成失败 | 标题加 `[cut]`，生成，等第一段后断流 | failed 50%，消息已确认 |
| 用户重试 | 去掉标题里的 `[cut]`，在失败记录上点 Retry job | 子任务成功，`retry_of_id` 指向失败的父任务 |
| Redis 暂停 | 在 C 执行 `docker compose stop redis`，创建任务，再执行 `docker compose start redis` | API 返回 pending，E 重连后空闲补发，任务成功 |

再做一次中途退出实验。用 IDE 启动 `app.summary_worker` 模块，工作目录设为 `backend`，环境变量照抄第 11 步，先关闭 E 中的普通 Worker。每轮只启用一个断点。

1. 在 `process` 的 `run_summary_job(job_id)` 调用前暂停。创建任务，命中后在 C 查 XPENDING，应有一条。停止调试进程，再从 E 重新启动。此时数据库仍为 pending，日志中出现 `replay=True`，任务成功。
2. 停掉普通 Worker，再启动调试。断点设在 `summary_tasks.py` 的 `last_saved = now`，第一段已提交。命中后停止调试，再从 E 启动。原记录应进入 failed，提示 Worker 中断。点击 Retry job，新任务从头生成。
3. 第三轮把断点放到 `process` 正常路径最后的 `acknowledge(message_id)`。命中时先用 SQL 确认任务已经 success。结束调试再启动，检查 Redis 待确认数归零，数据库事件总数保持相同。

这里的恢复依赖 Redis 保留流和消费组记录。如果整份 Redis 数据丢失，空闲补发可以找回有初始 pending 事件的等待任务，已经 running 的旧任务仍需要通过项目的取消和重新生成操作处理。本课保留已确认的流记录方便用 XRANGE 复盘，长期使用还要规划清理策略。

## 第 14 步 · 最终对照与检查

按下表逐个检查最终代码。两个新文件按小节顺序连接即可得到全文。每一行只列本课需要手写的部分。

| 位置 | 最终内容 |
| --- | --- |
| 根目录 `compose.override.yml` | 第 2 步的服务与顶层卷 |
| `backend/pyproject.toml`、`uv.lock` | 第 4 步由 uv 写入 |
| `backend/app/core/config.py` | 第 4 步的 Redis 地址和 `.env` 路径 |
| `backend/app/summary_queue.py` | 第 5.1、5.2、6.1、6.3、7 步，按顺序合并 |
| `backend/app/summary_tasks.py` | 第 8.1 步两处导入与完整创建函数 |
| `backend/app/api/routes/items.py`、`summary_jobs.py` | 第 8.2、8.3 步的导入及完整路由函数 |
| `backend/app/summary_worker.py` | 第 10.1～10.5 步，按顺序合并 |

窗口 C 先回到后端目录运行检查。

```powershell
cd D:\study\fastapi_learn\fastapi-study\backend
$lessonFiles = @("app/core/config.py", "app/summary_queue.py", "app/summary_worker.py", "app/summary_tasks.py", "app/api/routes/items.py", "app/api/routes/summary_jobs.py")
..\.venv\Scripts\ruff.exe check $lessonFiles
..\.venv\Scripts\ruff.exe format --check $lessonFiles
..\.venv\Scripts\mypy.exe $lessonFiles
..\.venv\Scripts\ty.exe check $lessonFiles
git status --short
```

**交作业时**　记录一个任务 UUID、对应的 API 与 Worker 日志、重复投递前后的事件行数，以及一次中断后重启的最终状态。请用自己的话解释为什么先 commit 再 XADD，为什么先处理再 XACK，以及为何重试会产生新的业务 UUID。

**讲义验证记录**　临时后端副本通过上述四项静态检查。使用独立 Redis 7 容器、隔离 PostgreSQL schema、FastAPI TestClient、本地模拟模型和独立的 Python Worker 进程，验证了等待、重复投递、第二个 Worker 启动保护、生成中取消、未领取和已提交终态的消息回放、50% 中断后的失败重试。补发实验通过模拟发布异常验证。浏览器操作和停止 Redis 的练习由你按步骤执行。

官方资料可按遇到的问题查阅。[Redis 消费组读取](https://redis.io/docs/latest/commands/xreadgroup/) · [消息确认](https://redis.io/docs/latest/commands/xack/) · [Python 客户端](https://redis.io/docs/latest/develop/clients/redis-py/connect/) · [PostgreSQL 会话锁](https://www.postgresql.org/docs/current/functions-admin.html#FUNCTIONS-ADVISORY-LOCKS) · [SQLAlchemy 连接管理](https://docs.sqlalchemy.org/en/20/core/connections.html#sqlalchemy.engine.Connection.detach)
