# 第 8 课 · 持久化摘要事件，用 SSE 断点续传

[课程大纲](../../COURSE.md) · [上一课](07-summary-polling.md) · 后端 · 已通过验收

第 7 课的详情接口给出任务当前的快照。如果用户在 30% 时断网，恢复连接时任务已成功，怎样找回中间的 60% 和 90%？本课把每次状态变化写入 `summary_event`，用一个 HTTP 响应按顺序发送。先用 PowerShell 调试，第 9 课再让 React 消费这条流。

**动手顺序**　先完成第 1～3 节，跑通写入与回滚。数据库验收通过后，再做第 4～6 节。代码按第 8 课验收版本整理，文件路径均相对项目根目录。

## 1. 约定事件和游标

在 [models.py](../../backend/app/models.py) 确认 `SummaryEvent` 已有 `job_id`、`seq`、`event`、`data` 和唯一约束 `uq_summary_event_job_seq`。已有迁移能满足本课要求。

| 字段 | 本课约定 |
| --- | --- |
| `id` | 事件行的 UUID 主键 |
| `job_id` | 归属的任务 UUID，决定订阅与授权范围 |
| `seq` | 每个任务独立从 1 递增，客户端记录最后一条处理成功的序号 |
| `event` | 取任务状态 `pending`、`running`、`success` 或 `failed` |
| `data` | 本次状态变更后的 `SummaryJobPublic` 完整 JSON 快照。后续有真实模型输出时再扩展增量文本 |

用 Spring MVC 的 `SseEmitter.send(...)` 理解一次发送。这里用 FastAPI 自带的 `EventSourceResponse` 声明返回 `text/event-stream`，用 `yield ServerSentEvent(...)` 逐条发送。相邻事件间有一个空行。下面是为便于阅读只保留部分字段的示意。

```text
id: 3
event: running
data: {"status":"running","progress":30}

id: 4
event: running
data: {"status":"running","progress":60}

```

**区分三个 ID**　URL 中的 `job_id` 选择任务，SSE 顶层的 `id` 取 `str(row.seq)`，JSON 内的 `data.id` 是任务 UUID。第 9 课的客户端按任务保存游标，处理完第 3 条后带 `?after=3` 重连。服务端按 `seq > 3` 返回后续记录。这里约定用查询参数传游标。

## 2. 先写入事件

新建 `backend/app/summary_events.py`，先写下面的导入与两个函数。`engine` 和 `col` 会在第 4 节读取事件时用到。

```python
import uuid

from sqlmodel import Session, col, func, select

from app.core.db import engine
from app.models import SummaryEvent, SummaryJob, SummaryJobPublic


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
```

- `model_dump(mode="json")` 让 UUID 和时间转换为可写入 JSON 列的值。把字典直接交给 SQLModel，后面读取时可以直接传给 `ServerSentEvent.data`。
- `append_event` 只向调用方的 Session 添加记录，事务由外层负责。类比 Spring，同一个事务里的任务 UPDATE 与事件 INSERT 要么一起提交，要么一起回滚。
- `MAX(seq) + 1` 依赖每个写入者都遵循同一规则。创建时新任务尚未对其他事务可见，后续写入前先用第 6 课的 `with_for_update=True` 锁住所属任务行。锁会串行化同一任务的写入，唯一约束提供最后一道检查。单独查询最大值无法保证并发安全。

### 2.1 创建时记录 pending

在 [items.py](../../backend/app/api/routes/items.py) 和 [summary_tasks.py](../../backend/app/summary_tasks.py) 都添加导入。

```python
from app.summary_events import append_event
```

在 `create_summary_job` 中找到 `session.flush()`。先插入任务满足外键，再写第 1 条事件。创建接口末尾应为以下顺序。

```python
    session.add(summary_job)
    session.flush()

    append_event(session, summary_job)

    response = SummaryJobPublic.model_validate(summary_job)

    session.commit()

    background_tasks.add_task(run_summary_job, response.id)

    return response
```

### 2.2 后台任务补三个调用点

打开 [summary_tasks.py](../../backend/app/summary_tasks.py)。先看清三个 `with Session(engine) as session, session.begin():` 的边界。每个事务成功路径调用一次 `append_event(session, job)`。

| 调用点 | 插入位置 | 应记录的内容 |
| --- | --- | --- |
| 领取 | 设置 10% 和 `updated_at` 之后，在第一个 with 内 | running 10% |
| 进度循环 | `if progress == 100` 代码块结束后，与该 if 同级，仍在 with 内 | running 30%、60%、90% 或 success 100% |
| 异常处理 | `except` 内新的事务中，设置 `failed`、错误消息和更新时间之后 | failed 及最后一次提交的进度 |

最容易出错的是第二处。保留第 6 课的模拟异常判断，循环尾部按以下缩进写。

```python
                if progress == 100:
                    item = job.item

                    if item is None:
                        raise RuntimeError("Item missing")

                    text = item.description or item.title

                    job.result = f"模拟摘要：{text[:80]}"
                    job.error = None
                    job.status = "success"

                append_event(session, job)
```

**调试**　在 `append_event` 看 `job.status`、`job.progress`、`seq` 和 `snapshot`。在外层 with 结束后，从另一个数据库连接查表。若事件只有 10% 和 100%，优先检查循环中的调用是否缩进到了 `if progress == 100` 里面。

## 3. 先验收数据库

重启后端，新建普通任务和标题以 `[fail]` 开头的测试任务。分别用 POST 返回的任务 ID 替换 SQL 中的示例 UUID。

```sql
SELECT seq, event, data->>'status' AS status,
       data->>'progress' AS progress, data->>'error' AS error,
       data->>'result' AS result
FROM public.summary_event
WHERE job_id = '00000000-0000-0000-0000-000000000000'
ORDER BY seq;
```

| seq | 普通任务 | 模拟失败任务 |
| --- | --- | --- |
| 1 | pending 0% | pending 0% |
| 2 | running 10% | running 10% |
| 3 | running 30% | running 30% |
| 4 | running 60% | running 60% |
| 5 | running 90% | failed 60% |
| 6 | success 100% | 流已结束 |

在模拟异常处，内存中的进度已经改成 90%，该事务抛出异常后回滚。异常处理重新读取到 60%，用新的事务提交 failed 和第 5 条事件。这里既要看到最后一条事件的进度正确，也要确认事件表里没有那条回滚掉的 90%。

**加深理解**　在调试环境中临时把异常放到 `append_event` 之后、退出 with 之前，并在抛出前调用 `session.flush()`。此时事件 INSERT 已经发给 PostgreSQL。回滚后重新查询，观察同一序号如何由失败事件使用。实验结束后恢复原来的异常位置。

## 4. 写按序读取的函数

继续在 `backend/app/summary_events.py` 中追加以下函数。

```python
def read_batch(job_id: uuid.UUID, after: int) -> tuple[list[SummaryEvent], bool]:
    with Session(engine) as session:
        job = session.get(SummaryJob, job_id)

        if job is None:
            return [], True

        finished = job.status in {"success", "failed"}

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
```

1. 每次读取创建一个短 Session，在返回这一批记录时释放连接。事件使用已加载的标量和 JSON 字段。
2. 先读取任务状态，再查事件。以项目当前的 PostgreSQL READ COMMITTED 为例，如果先查到空事件，恰在此时提交了最后一条事件，再读任务发现已完成，就可能提前结束而漏掉终态。这里先读取状态，遇到运行中的空批次会再查一轮。
3. 使用严格大于和升序，批次上限 50。满批时直接取下一批，避免历史积压时每批都额外等待一秒。
4. 任务已删除时停止流。已结束的任务仍然允许读取尚未消费的历史事件。

## 5. 提供带权限的 SSE 接口

[summary_jobs.py](../../backend/app/api/routes/summary_jobs.py) 已注册在 API 路由中。保留原有详情接口，合并以下导入、游标依赖和新路由。完整路径为 `GET /api/v1/summary-jobs/{job_id}/events?after=0`。

```python
import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app.api.deps import AccessibleSummaryJob, SessionDep
from app.models import SummaryJobPublic
from app.summary_events import latest_seq, read_batch

router = APIRouter(prefix="/summary-jobs", tags=["summary-jobs"])


@router.get("/{job_id}", response_model=SummaryJobPublic)
def read_summary_job(summary_job: AccessibleSummaryJob) -> SummaryJobPublic:
    return SummaryJobPublic.model_validate(summary_job)


def get_event_cursor(
    job: AccessibleSummaryJob,
    session: SessionDep,
    after: Annotated[int, Query(ge=0)] = 0,
) -> tuple[uuid.UUID, int]:
    job_id = job.id

    latest = latest_seq(session, job_id)

    if latest == 0:
        raise HTTPException(
            status_code=409,
            detail="No event history for this job",
        )

    if after > latest:
        raise HTTPException(
            status_code=422,
            detail="Cursor exceeds latest event",
        )

    session.close()

    return job_id, after


@router.get("/{job_id}/events", response_class=EventSourceResponse)
async def stream_summary_events(
    cursor: Annotated[tuple[uuid.UUID, int], Depends(get_event_cursor)],
) -> AsyncIterator[ServerSentEvent]:

    job_id, after = cursor

    while True:
        rows, finished = await run_in_threadpool(read_batch, job_id, after)

        for row in rows:
            yield ServerSentEvent(id=str(row.seq), event=row.event, data=row.data)

            after = row.seq

            if row.event in {"success", "failed"}:
                return
        if not rows:
            if finished:
                return

            await asyncio.sleep(1)
```

### 5.1 为什么在依赖中提前校验

`AccessibleSummaryJob` 复用第 2 课的所有者和管理员判断。在发送响应头之前处理查无记录、权限不足和非法游标，客户端才能拿到对应的 HTTP 错误码。任务 ID 与游标都是简单值。此处使用独立的只读订阅入口，完成查询后主动 `session.close()` 释放鉴权用的连接。后续循环只使用 `read_batch` 的短会话。

本课对历史数据采用明确的策略。第 8 课之前的任务可能没有事件，订阅返回 409，可继续用原详情接口查看。负数或超过当前最大序号的游标返回 422。终态游标等于最后序号时，返回空流并关闭。

### 5.2 为什么用 async def、await 和 yield

- `run_in_threadpool` 把同步 SQLModel 查询交给线程池，事件循环可以继续处理其他连接。
- `yield` 向框架提供一条事件，下次继续执行时从该行之后恢复。`return` 结束当前生成器。
- `await asyncio.sleep(1)` 只在任务还在运行且没有新事件时等待。`with Session` 在等待前已经退出。
- 这一版把浏览器每秒请求详情改成一次流式请求。服务端仍按订阅查询 PostgreSQL，每次查询批次包含任务和事件两次读取。后续可以结合第 24 课测量并发下的数据库负载。

## 6. 用 PowerShell 验收断线续传

### 6.1 准备测试

在 `backend` 中启动开发服务。先通过 Swagger 或 Items 页面创建新任务。用 POST 的响应 `id` 作为 `$jobId`。在已登录浏览器的 Network 详情请求中找到自己的 Authorization，请只复制 Bearer 后的令牌。将它输入本机 PowerShell 的隐藏输入框。

```powershell
$token = Read-Host "Access token" -MaskInput
$jobId = Read-Host "Summary job UUID"
$eventsUrl = "http://localhost:8000/api/v1/summary-jobs/$jobId/events"
curl.exe -i -N -H "Authorization: Bearer $token" "${eventsUrl}?after=0"
```

以上隐藏输入命令使用 PowerShell 7。`-i` 显示响应头，`-N` 禁用 curl 输出缓冲。先用已结束的新任务验证历史回放，检查 Content-Type 和事件顺序。再新建一个运行中的任务，换成它的 ID，检查事件随提交逐条出现。

### 6.2 中途断开

在普通任务收到 `id: 3` 后按 Ctrl+C。用相同的任务 ID 重新连接。

```powershell
curl.exe -i -N -H "Authorization: Bearer $token" "${eventsUrl}?after=3"
```

预期从 4 开始接收，结束于 6。可以故意等任务结束再重连，验证错过的 60% 和 90% 能从数据库读回。客户端只在处理完整条事件后推进游标。结束测试后使用 `Remove-Variable token` 清理当前变量。

### 6.3 验收清单

- [ ] 普通任务得到 6 条记录，失败任务得到 5 条。不同任务分别从 1 开始。
- [ ] 进度和事件在同一事务提交。失败时事件流没有错误的 90%。
- [ ] 最后一条事件的 `data` 与 GET 详情的 JSON 字段一致，包括结果、错误和更新时间。
- [ ] `after=3` 从 4 开始。普通任务结束后 `after=6` 返回空流，负数和越界值返回 422。
- [ ] 第二个普通用户订阅第一个用户的任务返回 403。不存在的任务返回 404，历史无事件的任务返回 409。
- [ ] 客户端断开后生成任务继续执行，重连后可以恢复消费。长连接等待期间没有一直占用读取 Session。

在 `backend` 目录运行静态检查。

```powershell
uv run ruff check app/summary_events.py app/summary_tasks.py app/api/routes/items.py app/api/routes/summary_jobs.py
uv run mypy app/summary_events.py app/summary_tasks.py app/api/routes/items.py app/api/routes/summary_jobs.py
```

**第 8 课复查记录**　用 50 条历史事件测试 `append_event`，转换为 `SummaryJobPublic` 时仅执行一次查询最大序号的 SELECT。之前用 `SummaryJob.model_validate(job)` 会触发关联加载，还会改变内存中的 ORM 关联引用。把 SQLAlchemy 的 SAWarning 视为错误后，正常、失败、105 条跨批次事件回放及断线恢复用例均通过。收到 1、2、3 后模拟断开，按 `after=3` 重连收到 4、5、6。

**复盘题**　如果把 `append_event` 放到提交任务状态之后的独立事务，进程在两次提交之间退出，重连还能拿到最后一条事件吗？试着从这个问题解释本课为什么要求同一事务。

[FastAPI 官方 SSE 教程](https://fastapi.tiangolo.com/tutorial/server-sent-events/) · [课程大纲](../../COURSE.md) · [上一课 · 第 7 课](07-summary-polling.md) · [下一课 · 第 9 课](09-react-sse.md)
