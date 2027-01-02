# 第 11 课 · 取消、重试与并发控制

[课程大纲](../../COURSE.md) · [上一课 · 历史摘要](10-summary-history.md) · 已通过验收

**先做一个预测**　任务已经写入 60% 的部分正文。后台线程正在 `time.sleep(3)`，此时用户在详情弹窗点击取消。三秒后，哪一行代码能阻止后台线程继续写入 90%？

先在 [summary_tasks.py](../../backend/app/summary_tasks.py) 找出答案，再做第 1～5 节。第 6 节提供并发实验和验收步骤，第 7 节集中列出可直接对照的参考代码。沿用项目现有的 FastAPI、PostgreSQL、React 和第 9 课的 SSE。

## 1. 画出状态转换

本课把任务的最终状态扩展为 `success`、`failed`、`cancelled`。约定取消保留最后一次已提交的进度，清空部分正文与错误信息。想继续执行时，用户可以发起新任务。

```text
pending ──领取──▶ running ──完成──▶ success
pending ──取消──▶ cancelled
running ──取消──▶ cancelled
running ──异常──▶ failed
```

| 用户动作 | 调用 | 任务和响应 |
| --- | --- | --- |
| Generate Summary | `POST /api/v1/items/{item_id}/summary-jobs` | 一次主动生成创建一个独立任务，返回 201 |
| Cancel job | `POST /api/v1/summary-jobs/{job_id}/cancel` | 等待中或执行中转为 cancelled，返回 200 |
| 再次取消 | 同一 cancel 路径 | 已取消返回原结果 200，成功或失败返回 409 |
| Retry job | `POST /api/v1/summary-jobs/{job_id}/retry` | 仅允许 failed，首次创建子任务，之后返回同一子任务，统一返回 200。其他状态返回 409 |
| Reconnect | 第 9 课事件 GET | 重新订阅当前 ID，任务总数不变 |
| Close / Back to history | 清理当前订阅 | 关闭浏览器这一端的连接，任务继续运行 |

### 1.1 本课如何定义“一次重试”

对于失败的 J1，约定最多存在一个直接重试任务 J2。重复点击、两个标签页同时操作、响应丢失后的重发，都以 J1 的 ID 找到同一个 J2。如果 J2 也失败，下一次应对 J2 发起重试，产生 J3。原始失败记录和事件一直保留。

```text
J1  failed    retry_of_id = NULL
J2  failed    retry_of_id = J1
J3  success   retry_of_id = J2
J4  success   retry_of_id = NULL    用户主动再次生成
```

第 1 课的普通创建接口仍按每次 POST 创建新任务。第 4 课的提交锁控制同一弹窗内的连点。第 11 课的服务端去重范围是同一任务的取消和失败重试。若将来要允许同一个父任务产生多个平行尝试，就需要给每次独立操作分配请求 ID，重新设计唯一约束。

### 1.2 和 Java 对照

| 你熟悉的机制 | 这次要观察的地方 |
| --- | --- |
| Hibernate 一级缓存 | 权限依赖和路由共享同一个 Session，同一个主键可能命中同一个 ORM 对象 |
| 悲观写锁 | `session.get(..., with_for_update=True)` 发起加锁查询 |
| 刷新持久化上下文 | `populate_existing=True` 让新查到的字段覆盖已加载的状态 |
| 事务边界 | 任务状态变更与事件一起提交，退出事务释放行锁 |
| 唯一约束 | 数据库限制同一父任务最多有一个直接子任务 |

## 2. 给重试任务记录来源

打开 [models.py](../../backend/app/models.py)，找到 `SummaryJob`。在 `__tablename__` 下方加入下列定义，原有字段继续使用。这个文件已经导入了 `uuid`、`Field` 和 `UniqueConstraint`。

```python
    __table_args__ = (
        UniqueConstraint(
            "retry_of_id",
            name="uq_summary_job_retry_of_id",
        ),
    )

    retry_of_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="summary_job.id",
        ondelete="SET NULL",
    )
```

另在 `SummaryJobPublic` 里增加这一行，让详情响应和新写入的事件快照都能带上来源。

```python
    retry_of_id: uuid.UUID | None = None
```

- 普通生成和旧任务的来源为空。PostgreSQL 这里的普通唯一约束允许多条 NULL，多个普通任务可以同时存在。
- 子任务指回父任务的主键。若单独删除父记录，`SET NULL` 允许保留子记录。删除整个 Item 时，现有的 `item_id` 级联删除继续生效。
- 直接复用当前 Item 的内容。重试时，后台在领取子任务时读取当时的标题和正文。若用户已编辑 Item，子任务会使用新内容。

### 2.1 写迁移

从第 10 课版本手写时，先确认当前库和迁移头均为 [07b95f0ff38b](../../backend/app/alembic/versions/07b95f0ff38b_add_summary_job_and_summary_event_tables.py)，再生成迁移。第 11 课验收版本已经包含 [0a5de1d9de0a](../../backend/app/alembic/versions/0a5de1d9de0a_link_summary_retries.py)，使用该版本时直接执行下方的升级和版本检查即可。

```powershell
cd backend
uv run alembic current
uv run alembic heads
uv run alembic revision --autogenerate -m "link summary retries"
```

打开新生成的迁移文件，保留 Alembic 生成的版本号和依赖关系。将本次变动限定为一列、一个自引用外键、一个唯一约束。开发库首次升级时 PostgreSQL 为外键分配了 `summary_job_retry_of_id_fkey`。在升级和降级函数中使用同一个名称，兼容已升级的数据库。第 7.1 节有对应的两个函数。

```powershell
uv run alembic upgrade head
uv run alembic current
```

检查旧任务仍然可查，`retry_of_id` 为 NULL。若开发进程已经加载新模型而数据库尚未升级，先完成迁移，再启动服务。

## 3. 先做取消，验证一次竞争

打开 [summary_jobs.py](../../backend/app/api/routes/summary_jobs.py)。沿用 [AccessibleSummaryJob](../../backend/app/api/deps.py)，让项目已有的登录、404 和权限检查先执行。按第 7.3 节补齐导入，先写 `lock_job` 和 `cancel_summary_job`。等第 4 节抽出创建函数后，再导入 `enqueue_summary_job`。

### 3.1 为什么已经查过一次还要再查

设取消请求叫 C，后台生成任务叫 W。按以下顺序执行一次。

| 时刻 | C 取消请求 | W 后台线程 |
| --- | --- | --- |
| 1 | 权限依赖读到 running 90% | |
| 2 | 准备获取行锁 | 获取行锁，写入 success 100% 和成功事件 |
| 3 | 等待行锁 | 提交并释放锁 |
| 4 | 获得锁，刷新后读到 success，返回 409 | |

在路由中直接依据权限依赖早先读到的 `running` 做决定，就有机会覆盖刚刚提交的成功。请把断点设在以下语句的前后，分别观察状态。

```python
job = session.get(SummaryJob, job_id, with_for_update=True, populate_existing=True)
```

在当前项目里，登录依赖和权限读取已经启动 Session 事务。沿用同一 Session，成功修改后执行一次 `session.commit()`。只读返回和异常路径由请求结束时的 Session 清理释放资源。观察旧值时先记下 `before = summary_job.status`，刷新可能直接改变原对象上的属性。

### 3.2 取消时写什么

1. 加锁并刷新。若状态已是 `cancelled`，直接返回当前快照。若是 `success` 或 `failed`，返回 409。
2. 对 `pending` 或 `running`，将状态改为 `cancelled`，保留进度，清空 `result` 和 `error`，更新 `updated_at`。
3. 调用 [append_event](../../backend/app/summary_events.py)，构造响应 DTO，最后提交事务。只有成功改变状态的请求会写取消事件。

**回到开头的问题**　现有 [run_summary_job](../../backend/app/summary_tasks.py) 在每轮休眠后重新开事务、加锁读取任务，再判断 `job.status != "running"`。若取消先提交，后台下次读到 `cancelled` 就直接返回。领取阶段只接收 `pending`，异常事务也只允许从 `running` 写入失败。这三处判断都要保留。

这是协作式取消。数据库可以先记录取消，正在休眠的线程会在下一个检查点退出。第 12 课接入模型后，还要考虑如何中断上游读取。

### 3.3 把 cancelled 接入 SSE 的两个结束条件

在 [summary_events.py](../../backend/app/summary_events.py) 的导入后定义共享常量。

```python
TERMINAL_STATUSES = frozenset({"success", "failed", "cancelled"})
```

把 `read_batch` 内的 `finished` 判断改成以下语句。

```python
        finished = job.status in TERMINAL_STATUSES
```

再在 [summary_jobs.py](../../backend/app/api/routes/summary_jobs.py) 里导入这个常量，修改 `stream_summary_events` 的逐条发送逻辑。

```python
            if row.event in TERMINAL_STATUSES:
                return
```

第一处处理游标已经越过最后一条事件的情况，第二处处理本次连接刚发出终态事件的情况。若只改第二处，浏览器带最终序号重连时可能一直等待。

## 4. 重试时保证只创建一个子任务

### 4.1 复用创建逻辑

第 1 课的 [create_summary_job](../../backend/app/api/routes/items.py) 已经具备创建记录、写初始事件、提交、注册后台任务的逻辑。把这些步骤提取到 [summary_tasks.py](../../backend/app/summary_tasks.py) 的 `enqueue_summary_job`，完整函数见第 7.2 节。普通生成调用时省略 `retry_of_id`，失败重试显式传入父任务 ID。

观察 `flush()` 和 `commit()` 的顺序。第一次 flush 先把新任务写入当前事务，接下来才能写入引用该任务的事件。一并提交后，后台使用自己的 Session 读取已提交的任务。这个函数使用 FastAPI 的进程内 BackgroundTasks。进程在提交后、任务真正开始前退出的恢复问题，留到第 13 课的独立 Worker。

### 4.2 为什么要锁父任务

假设两次请求都要为 J1 创建子任务。在第一次查询时，子任务可能还不存在。两次请求都能锁住的行是 J1。

1. A 获取 J1 的行锁，确认它是 failed，查不到子任务，于是创建 J2，写入初始事件并提交。
2. B 等待同一把锁。在项目默认 READ COMMITTED 隔离级别下，B 获锁后重新查询子任务，能看到刚提交的 J2。
3. B 返回 J2 的当前快照。A 收到的可能是 pending，B 收到的可能是 running，两次响应的 ID 应相同。数据库唯一约束进一步保护这条关系。

给 `retry_summary_job` 的 `existing` 判断和 `background_tasks.add_task` 打断点。重复提交同一个父任务时，观察注册后台任务的次数。

## 5. 在两个详情入口共用操作按钮

### 5.1 生成 SDK

后端启动后，在 Swagger 确认两个 POST 路由可见。从项目根目录另开 PowerShell。

```powershell
cd frontend
Invoke-WebRequest -Uri "http://localhost:8000/api/v1/openapi.json" -OutFile ".\openapi.json"
npm run generate-client
git diff --stat -- src/client
```

本项目的生成配置会生成 `SummaryJobsService.jobsCancelSummaryJob` 和 `SummaryJobsService.jobsRetrySummaryJob`。在 [SDK](../../frontend/src/client/sdk.gen.ts) 搜索名称确认。

### 5.2 让前端识别取消

打开 [summaryStream.ts](../../frontend/src/components/Items/summaryStream.ts)，在 `snapshot` 中补充来源字段并替换原状态校验。旧事件可能缺少来源字段，`.nullish()` 同时接受缺失与 null。

```ts
  retry_of_id: z.string().nullish(),
  status: z.enum(["pending", "running", "success", "failed", "cancelled"]),
```

在 [SummaryDetails.tsx](../../frontend/src/components/Items/SummaryDetails.tsx) 的 `connect` 循环里，把终态判断改为以下代码。沿用第 9 课已有的 `checkDetail`。

```tsx
          if (["success", "failed", "cancelled"].includes(next.status)) {
            terminal = next
            break
          }
```

在 `JobInfo` 的 pending 提示之前展示重试来源和取消状态。

```tsx
      {job.retry_of_id && <p>Retry of {job.retry_of_id}</p>}
      {job.status === "cancelled" && <p>Summary cancelled.</p>}
```

### 5.3 拆出 JobActions

沿用普通生成的 `networkMode: "always"`、`retry: false` 和 60 秒请求超时。离线点击时立即尝试请求，失败后允许用户刷新确认。可以在浏览器切到 Offline，点击 Retry job，关闭弹窗后恢复网络，检查 Network 里有没有延迟发出的重试请求。

在 [Items 组件目录](../../frontend/src/components/Items) 新建 `JobActions.tsx`，按第 7.4 节实现。先写一个按钮调通 cancel，再加 retry 分支。

- `useMutation` 根据操作类型选择接口。请求期间禁用按钮，关闭自动重试。服务端用状态判断、行锁和唯一约束处理重复操作。
- 取消成功后，`onCancelled` 立即把接口返回的快照交给父组件。旧任务可能因缺少事件而只读过一次详情，这时页面也能及时更新。活跃的 SSE 会继续读到终态并核对详情。若接口返回 409 而页面仍显示旧状态，用户可以点击 Refresh status，重新订阅并核对最新状态。
- 重试成功后展示 Open retry。点击时才切换到返回的子任务 ID。这样用户可以先看到旧任务的失败原因。
- 成功后让第 10 课的历史分页缓存失效。Summary Details 初始打开时仍按普通生成保存的最近 ID 加载，重试任务可从历史或父任务的 Open retry 进入。

### 5.4 切换任务时清理旧连接

`SummaryDetails` 和 [SummaryHistory](../../frontend/src/components/Items/SummaryHistory.tsx) 都已经有 `setJobId`。在两处 `<LiveJob>` 上传入 `onOpenJob={setJobId}`。切换 ID 后，现有的 `key` 会触发卸载，清理父任务的连接，子任务从 0 开始订阅。

把第 9 课原来的连接重试按钮改名为 Reconnect，保留它的 `onRetry` 回调。列表查询失败时的 Retry 仍由第 10 课的 `history.refetch()` 处理。

## 6. 调试与验收

### 6.1 复现取消和完成竞争

在 IDE 中以 Debug 方式运行一个后端实例。断点若支持线程级暂停，就选择只暂停命中的线程。暂停整个进程会让第二个 HTTP 请求也停下来。

**实验 A，取消先提交**

1. 在 `run_summary_job` 的 `time.sleep(3)` 行设置条件断点 `progress == 90`。此时变量指向下一次准备写入的进度，数据库中最近一次提交的是 60%。
2. 创建任务，命中后从 Swagger 或另一个浏览器窗口取消该任务。再取消一次，检查两次都是 200，状态为 cancelled，进度为 60。
3. 放行后台线程，观察它重新加锁后从哪个分支退出。查看数据库，确认没有后续 90% 和成功事件。

**实验 B，完成先提交**

1. 新建普通任务。在后台循环调用 `append_event(session, job)` 的位置设置条件 `progress == 100`。此时事务持有行锁，成功状态尚未提交。
2. 用另一个窗口发起取消。取消请求可以先读到上一次提交的 running，随后在 `lock_job` 等待。
3. 放行后台，等事务提交。检查取消请求返回 409，任务最终为 success 100%，成功事件是唯一的终态事件。

调试器若会暂停整个进程，可以在本地练习时给目标分支临时加几秒延迟。只在实验 B 的竞争窗口内延长持锁时间，完成后移除临时延迟。

### 6.2 复现并发重试

1. 为自己的测试 Item 设置以 `[fail]` 开头的标题，生成一次摘要。等它失败，复制任务 ID。将标题改回正常值，随后重试，这样新任务可以成功。
2. 打开两个标签页，分别在历史中找到同一条 failed 记录。先试两边点击 Retry job，对比两次响应里的 ID。
3. 要更集中地发出请求，在已登录的 Items 页开发者工具 Console 中执行下列练习。将 ID 替换为自己刚刚生成的另一条失败任务，确保该任务尚未重试。示例使用本地开发后端地址，令牌只放在请求头里。

```js
const parentId = "替换为失败任务 ID"
const retryUrl = `http://localhost:8000/api/v1/summary-jobs/${parentId}/retry`
const retryOnce = async () => {
  const response = await fetch(retryUrl, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${localStorage.getItem("access_token")}`,
    },
  })
  const job = await response.json()
  return { http: response.status, id: job.id, status: job.status }
}
console.table(await Promise.all(Array.from({ length: 4 }, retryOnce)))
```

4. 观察 4 次响应的 ID，再检查数据库中这个父任务的直接子任务数量。可将标题保留为 `[fail]` 再做一轮，观察子任务本身失败后的重试链。

### 6.3 在数据库对账

将占位符替换为本次实验的任务 UUID。查询取消事件时使用被取消的 ID，查重试链时使用失败父任务的 ID。

```sql
SELECT id, retry_of_id, status, progress, result, error
FROM summary_job
WHERE id = '<父任务 UUID>' OR retry_of_id = '<父任务 UUID>'
ORDER BY created_at, id;

SELECT seq, event, data ->> 'progress' AS progress,
       data ->> 'result' AS result, data ->> 'retry_of_id' AS retry_of_id
FROM summary_event
WHERE job_id = '<要核对的任务 UUID>'
ORDER BY seq;
```

| 场景 | 验收标准 |
| --- | --- |
| 等待中取消，后台随后领取 | 保持 cancelled 0%，领取直接退出 |
| 60% 连续取消 | 只有一条 cancelled 事件，进度 60%，正文清空 |
| 终态事件已读完，再以最终序号请求事件流 | 连接正常结束 |
| 完成先提交 | 取消返回 409，成功结果可读 |
| 失败父任务同时重试 4 次 | 返回同一子任务 ID，只有一条初始 pending 事件，一次后台注册 |
| 重试 running、success 或 cancelled | 返回 409 |
| 普通用户操作他人任务 | 取消和重试均为 403 |
| 没有登录、任务不存在 | 分别返回 401 和 404 |
| 重试前已存在的历史任务 | 旧快照可解析，原来的 409 详情回退仍可用 |
| 没有事件的 pending 旧任务，从详情回退页面执行取消 | 立即显示 cancelled，取消按钮消失 |
| 关闭弹窗、重新连接、返回历史 | 只清理或重建当前连接，数据库中没有新增业务操作 |
| 连续两次主动 Generate Summary | 返回两个不同的 ID，状态互相独立 |

### 6.4 运行检查

从项目根目录执行。迁移文件还要人工核对约束名称、升级顺序和降级顺序。

```powershell
cd backend
$lessonFiles = @("app/models.py", "app/summary_tasks.py", "app/summary_events.py", "app/api/routes/items.py", "app/api/routes/summary_jobs.py")
..\.venv\Scripts\ruff.exe check $lessonFiles
..\.venv\Scripts\ruff.exe format --check $lessonFiles
..\.venv\Scripts\mypy.exe $lessonFiles
..\.venv\Scripts\ty.exe check $lessonFiles
cd ..\frontend
.\node_modules\.bin\tsc.cmd --noEmit -p tsconfig.build.json
..\node_modules\.bin\biome.cmd check src/components/Items/summaryStream.ts src/components/Items/JobActions.tsx src/components/Items/SummaryDetails.tsx src/components/Items/SummaryHistory.tsx
```

## 7. 功能验收版本

模型与 SSE 的逐处替换见第 2、3.3 和 5.2 节。以下是其余完整函数、新组件和接入代码。

### 7.1 Alembic 迁移的两个函数

使用生成文件中的 `from alembic import op` 和 `import sqlalchemy as sa`。同名约束只创建一次，直接替换生成的两个函数。

```python
def upgrade() -> None:
    op.add_column("summary_job", sa.Column("retry_of_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "summary_job_retry_of_id_fkey",
        "summary_job",
        "summary_job",
        ["retry_of_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_unique_constraint(
        "uq_summary_job_retry_of_id", "summary_job", ["retry_of_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_summary_job_retry_of_id", "summary_job", type_="unique")
    op.drop_constraint(
        "summary_job_retry_of_id_fkey", "summary_job", type_="foreignkey"
    )
    op.drop_column("summary_job", "retry_of_id")
```

### 7.2 创建和初始事件

在 [summary_tasks.py](../../backend/app/summary_tasks.py) 中增加 `from fastapi import BackgroundTasks`，模型导入改为 `from app.models import SummaryJob, SummaryJobPublic, get_datetime_utc`。在现有 `run_summary_job` 下方追加函数。

在领取任务的事务内，紧跟 `text = item.description or item.title` 写下 `should_fail = item.title.startswith("[fail]")`。90% 时用 `if progress == 90 and should_fail:` 判断模拟失败。运行中修改标题只影响后续领取的任务，可以用这个方法验证重试读取的是新内容。

```python
def enqueue_summary_job(
    session: Session,
    background_tasks: BackgroundTasks,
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
    background_tasks.add_task(run_summary_job, response.id)
    return response
```

在 [items.py](../../backend/app/api/routes/items.py) 中，将原先对 `append_event` 和 `run_summary_job` 的两个导入替换为一行。

```python
from app.summary_tasks import enqueue_summary_job
```

保留 `create_summary_job` 的原装饰器、参数、Item 查询和权限判断。从构造 `SummaryJob` 到原 `return response` 整段替换为以下调用。

```python
    return enqueue_summary_job(session, background_tasks, item_id)
```

### 7.3 两个操作接口

在 [summary_jobs.py](../../backend/app/api/routes/summary_jobs.py) 中保留标准库导入，将其余导入调整为下面的内容。

```python
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlmodel import Session, select

from app.api.deps import AccessibleSummaryJob, SessionDep
from app.models import SummaryJob, SummaryJobPublic, get_datetime_utc
from app.summary_events import TERMINAL_STATUSES, append_event, latest_seq, read_batch
from app.summary_tasks import enqueue_summary_job
```

文件末尾加入以下函数。路由沿用 `/summary-jobs` 前缀。第 3.3 节中的 SSE 结束条件也需要同步。

```python
def lock_job(session: Session, job_id: uuid.UUID) -> SummaryJob:
    job = session.get(SummaryJob, job_id, with_for_update=True, populate_existing=True)
    if job is None:
        raise HTTPException(status_code=404, detail="Summary job not found")
    return job


@router.post("/{job_id}/cancel", response_model=SummaryJobPublic)
def cancel_summary_job(
    summary_job: AccessibleSummaryJob,
    session: SessionDep,
) -> SummaryJobPublic:
    job = lock_job(session, summary_job.id)
    if job.status == "cancelled":
        return SummaryJobPublic.model_validate(job)

    if job.status not in {"pending", "running"}:
        raise HTTPException(status_code=409, detail="Job already finished")

    job.status = "cancelled"
    job.result = None
    job.error = None
    job.updated_at = get_datetime_utc()

    append_event(session, job)

    response = SummaryJobPublic.model_validate(job)

    session.commit()

    return response


@router.post("/{job_id}/retry", response_model=SummaryJobPublic)
def retry_summary_job(
    summary_job: AccessibleSummaryJob,
    session: SessionDep,
    background_tasks: BackgroundTasks,
) -> SummaryJobPublic:
    parent = lock_job(session, summary_job.id)
    if parent.status != "failed":
        raise HTTPException(status_code=409, detail="Only failed jobs can be retried")

    existing = session.exec(
        select(SummaryJob).where(SummaryJob.retry_of_id == parent.id)
    ).one_or_none()
    if existing is not None:
        return SummaryJobPublic.model_validate(existing)

    return enqueue_summary_job(
        session, background_tasks, parent.item_id, retry_of_id=parent.id
    )
```

### 7.4 frontend/src/components/Items/JobActions.tsx

```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { isAxiosError } from "axios"

import { type SummaryJobPublic, SummaryJobsService } from "@/client"
import { Button } from "@/components/ui/button"

interface JobActionsProps {
  job: SummaryJobPublic
  onCancelled: (saved: SummaryJobPublic) => void
  onOpenJob: (id: string) => void
  onRefresh: () => void
}

export default function JobActions({
  job,
  onCancelled,
  onOpenJob,
  onRefresh,
}: JobActionsProps) {
  const queryClient = useQueryClient()
  const action = useMutation({
    retry: false,
    networkMode: "always",
    mutationFn: async (operation: "cancel" | "retry") => {
      const options = { path: { job_id: job.id }, timeout: 60000 }
      const response =
        operation === "cancel"
          ? await SummaryJobsService.jobsCancelSummaryJob(options)
          : await SummaryJobsService.jobsRetrySummaryJob(options)
      return response.data
    },
    onSuccess: (saved, operation) => {
      if (operation === "cancel") onCancelled(saved)
      void queryClient.invalidateQueries({
        queryKey: ["summary-jobs", "history", saved.item_id],
      })
    },
  })

  if (action.isSuccess && action.variables === "retry") {
    const childId = action.data.id
    return <Button onClick={() => onOpenJob(childId)}>Open retry</Button>
  }

  const canCancel = job.status === "pending" || job.status === "running"
  if (!canCancel && job.status !== "failed") return null

  if (action.isError) {
    const conflict =
      isAxiosError(action.error) && action.error.response?.status === 409
    return (
      <div className="grid gap-2">
        <p role="alert">
          {conflict ? "Job status changed." : "Could not confirm the request."}
        </p>
        <Button variant="outline" onClick={onRefresh}>
          Refresh status
        </Button>
      </div>
    )
  }

  return (
    <Button
      variant="outline"
      disabled={action.isPending || action.isSuccess}
      onClick={() => action.mutate(canCancel ? "cancel" : "retry")}
    >
      {canCancel ? "Cancel job" : "Retry job"}
    </Button>
  )
}
```

### 7.5 LiveJob 的接入点

在 [SummaryDetails.tsx](../../frontend/src/components/Items/SummaryDetails.tsx) 里，紧接在本地 `summaryStream` 导入之前添加以下导入。

```tsx
import JobActions from "./JobActions"
```

更新 Props 和函数声明。

```tsx
interface LiveJobProps {
  jobId: string
  onOpenJob: (id: string) => void
  onRetry: () => void
}

export function LiveJob({ jobId, onOpenJob, onRetry }: LiveJobProps) {
```

在 `connect` 循环中，将 `setJob(next)` 换成下面的写法。取消接口可能先返回，随后收到排队中的旧进度。用函数式更新检查最新状态，已经取消的任务保留取消快照，同时继续推进游标，直到收到终态并核对详情。

```tsx
          setJob((current) =>
            current?.status === "cancelled" ? current : next,
          )
```

在返回的 JSX 中，紧接 `{job && <JobInfo job={job} />}` 放置以下组件。这里的 `failed` 表示订阅或核对详情发生异常，业务失败通过 `job.status === "failed"` 表达。

```tsx
      {job && !failed && (
        <JobActions
          job={job}
          onCancelled={(saved) => {
            setJob(saved)
            setNotice("")
          }}
          onOpenJob={onOpenJob}
          onRefresh={onRetry}
        />
      )}
```

在 [SummaryDetails.tsx](../../frontend/src/components/Items/SummaryDetails.tsx) 和 [SummaryHistory.tsx](../../frontend/src/components/Items/SummaryHistory.tsx) 两处使用同一组属性。

```tsx
<LiveJob
  key={`${jobId}:${attempt}`}
  jobId={jobId}
  onOpenJob={setJobId}
  onRetry={() => setAttempt((value) => value + 1)}
/>
```

## 8. 复盘

1. 取消接口返回 200 后，为什么后台线程可能还在运行？下次写入前依靠哪两个条件保护最终状态？
2. 如果锁住 J1 之后仍沿用获取权限时的旧状态，可能出现什么结果？
3. 两个请求都查不到子任务，谁来决定第一个创建者？数据库唯一约束能处理哪类错误？
4. 连接重试、失败重试、主动生成各自会创建几条任务记录？

**验收记录**　在独立 PostgreSQL schema 中用本课代码执行了迁移降级与升级，保留了旧任务。用同步信号控制后台停顿，60% 时并发取消 3 次只写入 1 条取消事件。最后一次写入前取消，任务保持 cancelled 90%。完成先提交时，取消返回 409，任务保持 success 100%。并发重试 4 次只产生 1 条子任务和 1 次后台函数调用。

Chrome 连接 FastAPI 与隔离数据库，验证了最近任务取消、从历史重新打开、旧快照解析、重试子任务显示来源、重复重试复用同一 ID，以及无事件旧任务回退详情后的取消操作。Ruff、mypy、ty、TypeScript 和 Biome 检查通过。

[课程大纲](../../COURSE.md) · [上一课 · 查看历史摘要](10-summary-history.md)
