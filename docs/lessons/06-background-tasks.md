# 第 6 课 · 让摘要任务在后台分阶段执行

[课程大纲](../../COURSE.md) · [上一课](05-summary-details.md) · 已通过功能验收

在 Items 页面生成一条摘要，创建请求立即返回任务 ID。打开 Summary Details 可以看到 `running`，约 12 秒后重新打开就能看到模拟摘要。这一课练习后台执行、事务提交和失败恢复。第 7 课会在弹窗中自动刷新进度。

## 1. 先从响应时间入手

在 [创建路由](../../backend/app/api/routes/items.py) 增加 `background_tasks: BackgroundTasks` 参数，FastAPI 会自动注入。先用一个只等待几秒的 `run_summary_job` 观察执行顺序，再按第 5 节补齐数据更新。

1. 保留现有的 Item 查询和权限校验。`session.add` 后调用 `flush()` 发出 INSERT，再把当前实体转换成 `SummaryJobPublic`。此时 DTO 保存了 `pending`、0 和新建任务的 UUID。
2. 调用 `session.commit()`。另一连接现在可以读取这条任务。这里可以对照 Hibernate，`flush` 负责同步 SQL，`commit` 负责提交事务。
3. 用 `background_tasks.add_task(run_summary_job, response.id)` 注册函数和参数。若写成 `run_summary_job(response.id)`，Python 会先求值，在请求内直接执行函数。
4. 返回 DTO。框架发送响应体后才执行回调。创建响应始终表示创建时的快照，第一次 GET 时任务可能已经处在 `running`。

**断点**　分别停在 `session.commit()` 前、`return response` 和后台函数入口。在 Chrome Network 中观察 POST，在独立的 PostgreSQL 连接里观察新行何时可见。用 IDE 调试时可以只暂停命中断点的线程，便于其他请求继续执行。

## 2. 选择执行方式

可以用 Spring 的 `@Async` 理解把耗时工作交给其他执行单元的动机。项目里的 `BackgroundTasks` 由响应对象在发送完响应体后驱动。同步函数通过线程池执行，异步函数由事件循环等待。

| 调用 | 等待时发生什么 |
| --- | --- |
| `def` 中的 `time.sleep(3)` | 当前工作线程阻塞三秒。本课用它配合现有同步 SQLModel Session |
| `async def` 中的 `await asyncio.sleep(3)` | 协程暂停，事件循环可以调度其他协程 |
| `async def` 中直接调用 `time.sleep(3)` | 事件循环线程被阻塞，其他协程也要等待 |

项目的 [engine](../../backend/app/core/db.py) 在应用内共享。[请求依赖](../../backend/app/api/deps.py) 为请求提供 Session。后台函数只接收 UUID，每次操作通过自己的 Session 查询和更新数据。它运行在应用进程内，进程中断可能留下未完成的任务，第 13 课再引入独立 Worker。

## 3. 跟踪每个事务

`with Session(engine) as session, session.begin():` 包含两层上下文。外层关闭 Session，内层正常退出时提交、异常向外传播时回滚。可以对应到 Java 的 try-with-resources 和 TransactionTemplate。

| 时点 | 事务内执行的操作 | 另一个连接在提交后看到的状态 |
| --- | --- | --- |
| 创建 | 插入任务，生成 DTO | pending 0% |
| 领取 | `SELECT … FOR UPDATE` 取得行锁，确认状态为 pending | running 10% |
| 约 3 秒 | 读取 running 任务并更新 | running 30% |
| 约 6 秒 | 提交下一阶段 | running 60% |
| 约 9 秒 | 正常提交或触发模拟异常 | running 90% 或回滚后由新事务写入 failed 60% |
| 约 12 秒 | 截取描述或标题的前 80 个字符，与完成状态一起提交 | success 100% |

**为什么休眠写在事务外面？** 每次循环先等待，再开启短事务。等待期间释放数据库连接和行锁，详情请求也有机会读到已提交的中间结果。如果把循环放进一个大事务，其他连接可能只看到起点和终点。

**为什么保留行锁和状态判断？** 两个执行者同时领取同一条任务，第二个需要等待第一个结束领取事务。它取得锁后读到 `running`，直接返回。再次执行已完成或已失败的任务，也会在入口被拦截。`session.get` 返回的实体已经由 Session 管理，修改属性后由 ORM 在提交时进行脏检查。

## 4. 手动复现与验收

准备两条 Item，正常标题用「事务管理学习笔记」，正文写一段超过 80 字的文字。另一条标题用 `[fail] 测试摘要失败`。在同一页面依次生成任务，记下两次 POST 的响应 ID。第 5 课的最近任务映射存放在页面内存里，练习时可以关闭并重新打开详情。

```sql
SELECT id, item_id, status, progress, result, error, created_at, updated_at
FROM public.summary_job
ORDER BY created_at DESC
LIMIT 10;
```

- [ ] POST 返回 201、`pending`、0。执行期间重新打开详情，可以看到已提交的中间进度。
- [ ] 成功后显示 `success`、100%、模拟摘要，`error` 为空。正文为空时取标题。
- [ ] 在 `raise RuntimeError("Simulated failure")` 停下，当前 ORM 对象的进度是 90，另一个连接仍读到 60。
- [ ] 放行异常，在 `except` 内重新查询后停下。对象的进度恢复为 60。退出该事务后，详情显示 `failed`、60%、失败提示，`result` 为空。日志能查到任务 ID 和异常堆栈。
- [ ] 多次读取终态，核对时间和结果。重复调用后台函数时入口会跳过终态任务。

**本次实测**　Chrome 操作 Items 页面，浏览器请求转给 FastAPI 应用，使用独立 PostgreSQL schema 和真实事务。正常任务从 10% 依次提交到 100%，失败任务在 60% 后写入 failed。另取一条任务同时启动两个执行者，只有一次领取写入。验证结束后清理了测试 schema。

## 5. 本课最终代码

以下代码按项目 Ruff 规范整理了导入与换行。

### backend/app/api/routes/items.py

在现有导入中加入 `BackgroundTasks` 和 `run_summary_job`，其他模型和权限依赖沿用第 2 课。

```python
from fastapi import APIRouter, BackgroundTasks, HTTPException

from app.summary_tasks import run_summary_job
```

替换原来的创建方法。

```python
@router.post(
    "/{item_id}/summary-jobs", status_code=201, response_model=SummaryJobPublic
)
def create_summary_job(
    session: SessionDep,
    current_user: CurrentUser,
    item_id: uuid.UUID,
    background_tasks: BackgroundTasks,
) -> SummaryJobPublic:
    item = session.get(Item, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    check_item_access(item, current_user)
    summary_job = SummaryJob(item_id=item.id)

    session.add(summary_job)
    session.flush()

    response = SummaryJobPublic.model_validate(summary_job)

    session.commit()

    background_tasks.add_task(run_summary_job, response.id)

    return response
```

### backend/app/summary_tasks.py

```python
import logging
import time
import uuid

from sqlmodel import Session

from app.core.db import engine
from app.models import SummaryJob, get_datetime_utc

logger = logging.getLogger(__name__)


def run_summary_job(job_id: uuid.UUID) -> None:
    with Session(engine) as session, session.begin():
        job = session.get(SummaryJob, job_id, with_for_update=True)

        if job is None or job.status != "pending":
            return

        job.status = "running"
        job.progress = 10
        job.updated_at = get_datetime_utc()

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
```

---

[课程大纲](../../COURSE.md)　·　[上一课 · 第 5 课](05-summary-details.md)　·　[下一课 · 第 7 课](07-summary-polling.md)
