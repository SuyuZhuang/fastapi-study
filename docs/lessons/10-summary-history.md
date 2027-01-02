# 第 10 课 · 查看历史摘要

[课程大纲](../../COURSE.md) · [第 9 课](09-react-sse.md) · [第 11 课](11-summary-concurrency.md) · 已通过验收

**本课任务**　在 Items 的行菜单增加 Summary History。刷新浏览器后仍能查看同一条 Item 的多次摘要。每页 5 条，点一条看详情，返回时保留页码，关闭再打开从第一页开始。

先做第 1～3 节，拿到可调试的 GET 接口。接着做第 4～5 节，接通页面，最后按第 6 节验收。第 7 节集中列出要写的代码，遇到困难时再展开对照。

## 1. 先复现一个用户问题

1. 找一条自己的 Item A，先生成一次摘要，等它成功。修改描述再生成一次，确认两次任务 ID 不同。后面翻页实验需要至少 6 条任务，可使用已有历史记录。
2. 打开 Summary Details，观察最近一次的正文。刷新页面再打开，在 [SummaryDetails.tsx](../../frontend/src/components/Items/SummaryDetails.tsx) 的 `getQueryData` 处打断点，查看 `last-created` 对应的值。
3. 在数据库客户端执行下列 SQL，把占位符换成 A 的完整 UUID。对照 [GenerateSummary.tsx](../../frontend/src/components/Items/GenerateSummary.tsx) 中的 `setQueryData`，解释为什么数据库里有多条记录，而弹窗以前只知道最近一次任务。

```sql
SELECT id, status, progress, created_at
FROM summary_job
WHERE item_id = '<A 的 UUID>'
ORDER BY created_at DESC NULLS LAST, id DESC
LIMIT 5 OFFSET 0;
```

把 `OFFSET 0` 改为 `OFFSET 5`。想想若每条任务有 6 个事件，历史列表应该有几行。这里一行代表一次生成任务，`summary_event` 留给第 9 课的事件回放。

## 2. 从接口契约写到 SQL

### 2.1 先定请求和返回值

沿用第 1 课的资源路径，通过请求方法表达动作。POST 创建一次任务，GET 查询该 Item 下的任务。

```http
GET /api/v1/items/{item_id}/summary-jobs?skip=0&limit=5
```

- `item_id` 表示父资源的 UUID。拿它查 Item 并执行权限判断。打开某行详情时使用该行的任务 `id`。
- `skip` 默认 0，最小 0，上限为 `2**63 - 1`。`limit` 默认 5，范围 1～50。与 [Items 列表](../../backend/app/api/routes/items.py) 的分页参数命名一致。
- 响应中 `count` 是该 Item 的任务总数，`data` 是当前页。7 条任务的第二页应返回 2 行，`count` 仍为 7。

以只有一条任务的 Item 为例，响应如下。

```json
{
  "data": [
    {
      "id": "359332c0-d2a1-4ad0-865b-34e0811e88dc",
      "status": "success",
      "progress": 100,
      "created_at": "2026-12-30T08:30:00"
    }
  ],
  "count": 1
}
```

### 2.2 写两个响应 DTO

打开 [models.py](../../backend/app/models.py)，在 `SummaryJobPublic` 后面写两个类。

1. `SummaryJobListEntry` 表示列表单行，只声明上面四个字段。沿用现有模型的 UUID、字符串、整数和可空时间类型。
2. `SummaryJobsPublic` 按同文件 `ItemsPublic` 的结构定义 `data` 和 `count`。在 Java 中可类比一个包含 `List<SummaryJobListEntry>` 与 `total` 的分页 DTO。
3. 两个类都继承 `SQLModel`，作为响应模型使用。本课直接查询已有的 `summary_job` 表，无需数据库迁移。

### 2.3 实现 GET 路由

打开 [items.py](../../backend/app/api/routes/items.py)，先读 `read_items` 如何做分页，再读 `create_summary_job` 如何检查 Item 访问权限。把 `read_summary_jobs` 写在创建接口后面。

1. 路由已有 `/items` 前缀，路径写为 `"/{item_id}/summary-jobs"`。补齐导入，参数使用 `Annotated[int, Query(...)]`。在 Swagger 里观察默认值和范围。
2. 使用 `session.get(Item, item_id)` 查父资源，缺失返回 404。随后调用 [check_item_access](../../backend/app/api/deps.py)，让所有者和管理员通过，其他普通用户收到 403。先做权限判断，再查询总数。
3. 提取可复用的 SQL 条件 `belongs_to_item = SummaryJob.item_id == item_id`。这里利用 ORM 的运算符重载构造 WHERE 表达式，类似 JPA Criteria 的 `cb.equal(...)`。总数查询和分页查询共用这条条件。
4. 用 `select(func.count()).select_from(SummaryJob)` 查总数。分页 SQL 只选列表需要的四列，调用 `.offset(skip).limit(limit)`。返回的是含命名列的行，通过 `SummaryJobListEntry.model_validate(row)` 转成 DTO。
5. 用两个字段排序。时间相同时按唯一 ID 降序打破平局，空时间排在最后。UUID 在此用于确定顺序，生成时间以 `created_at` 为准。

```python
.order_by(
    col(SummaryJob.created_at).desc().nulls_last(),
    col(SummaryJob.id).desc(),
)
```

**断点**　停在读取 `rows` 后的 `return`。观察 `item.id`、`count`、`len(rows)`，有数据时查看 `rows[0].id`。把第二页的 ID 与第 1 节 SQL 对照。若 `count` 等于第二页的行数，检查是否把 `limit` 放进了计数查询。

**分页边界**　对同一批数据，两个排序字段能确定唯一顺序。两次请求之间若有新记录插到第一页，OFFSET 可能把原先的末行再次带到第二页。可以先取第一页、新增一条任务、再取第二页来观察这个现象。本课按现有项目的 OFFSET 约定实现，验收顺序时固定数据集。

**参数边界实验**　Python 的 `int` 能表示比 Java 的 `long` 更大的数。本项目的 PostgreSQL 在执行 `OFFSET` 时使用有符号 64 位整数。只设置 `ge=0` 时，`skip=9223372036854775808` 会通过入口校验，随后数据库抛出 `NumericValueOutOfRange`，接口返回 500。给 `Query` 增加 `le=2**63 - 1` 后，用同一个请求验证返回 422。复用已带认证头的请求，直接编辑 URL 中的十进制数字，避免前端数值转换造成精度损失。

## 3. 用 SQL 日志定位 N+1

在 [db.py](../../backend/app/core/db.py) 现有的 `create_engine(...)` 调用中临时增加 `echo=True`，重启本地后端。关闭正在接收 SSE 的弹窗，在 [Swagger](http://localhost:8000/docs) 中授权登录。只统计单次历史 GET 对应的 SELECT，跳过启动时的数据库探测和事务日志。实验后移除 `echo=True`。

| 查询 | 来源 | 目的 |
| --- | --- | --- |
| 1 | `get_current_user` | 根据令牌中的用户 ID 查用户 |
| 2 | `session.get(Item, item_id)` | 读取父资源，供权限判断使用 |
| 3 | `count_statement` | 获取该 Item 的任务总数 |
| 4 | `statement` | 读取当前页四个字段 |

**对照实验**　在权限判断之后临时插入下列代码，在 `sizes` 赋值后打断点。每次用独立请求，先试 `limit=1`，再试 `limit=5`。只统计这段临时代码额外触发的查询。完成后删掉这两行，恢复第 2 节实现。

```python
sample = session.exec(select(SummaryJob).where(belongs_to_item).limit(limit)).all()
sizes = [len(job.events) for job in sample]
```

假设 A 至少有 5 条任务。第一行查任务，第二行逐个读取尚未加载的 `events` 集合。与 Hibernate 的懒加载集合类似，5 个不同任务会额外查询 5 次事件表，这两行合计执行 6 条 SELECT。即使某个任务没有事件，也要查询后才能知道集合为空。

另外观察一次调试器行为。展开 ORM 对象的关联属性也可能触发加载。数 SQL 时优先看日志和普通字段。列表只展示四个标量字段，选中一条后才订阅这一条任务的事件。

## 4. 生成 TypeScript SDK

先在 Swagger 验证 GET 返回 200，检查同一路径下的 POST 仍可用。后端与前端开发服务的启动方式见 [开发说明](../../development.md)。从项目根目录打开 PowerShell，执行以下命令。

```powershell
cd frontend
Invoke-WebRequest -Uri "http://localhost:8000/api/v1/openapi.json" -OutFile ".\openapi.json"
npm run generate-client
git diff --stat -- src/client
```

[生成配置](../../frontend/openapi-ts.config.ts) 按标签分组。查看 [sdk.gen.ts](../../frontend/src/client/sdk.gen.ts) 中的 `ItemsService.readSummaryJobs`，再看 [types.gen.ts](../../frontend/src/client/types.gen.ts) 中的 `SummaryJobsPublic`。如果方法缺失，先搜索刚下载的 OpenAPI 文件是否包含 `read_summary_jobs`，检查后端进程是否已加载新路由。生成目录由命令维护。

注意两层 `data`。SDK 的 `response.data` 是完整分页 DTO，`response.data.data` 才是当前页数组。`queryFn` 返回第一层，这样渲染时仍可读取 `count`。

## 5. 把分页查询接入 React

### 5.1 先让菜单和弹窗工作

1. 在 [Items 组件目录](../../frontend/src/components/Items) 新建 `SummaryHistory.tsx`，先对照 [SummaryDetails.tsx](../../frontend/src/components/Items/SummaryDetails.tsx) 实现弹窗外壳。默认导出 `SummaryHistory`，接收 `item: ItemPublic`。保留菜单项的 `event.preventDefault()`，避免打开弹窗时菜单立即卸载。
2. 在 [ItemActionsMenu.tsx](../../frontend/src/components/Items/ItemActionsMenu.tsx) 导入组件，在 Summary Details 后面加 `<SummaryHistory item={item} />`。先确认 A、B 两行菜单打开后各自显示正确的标题。
3. 把页码和选中的任务 ID 放在内层 `HistoryContent`。使用 `{open && <HistoryContent key={item.id} itemId={item.id} />}` 挂载。关闭时卸载内层，重新打开时页码回到 0。

### 5.2 先把翻页做通

对照 [Items 页面](../../frontend/src/routes/_layout/items.tsx) 的请求与查询键。在 `HistoryContent` 中先实现 `page` 和列表，默认每页 5 条。以下查询片段加入了下一步用到的 `jobId`，先将它声明为 `useState<string>()`。

```tsx
  const [page, setPage] = useState(0)
  const [jobId, setJobId] = useState<string>()
  const [attempt, setAttempt] = useState(0)
  const skip = page * PAGE_SIZE

  const history = useQuery({
    queryKey: ["summary-jobs", "history", itemId, skip, PAGE_SIZE],
    enabled: !jobId,
    retry: false,
    queryFn: async ({ signal }) => {
      const response = await ItemsService.readSummaryJobs({
        path: { item_id: itemId },
        query: { skip, limit: PAGE_SIZE },
        signal,
      })
      return response.data
    },
  })
```

| 状态 | 谁保存 | 意义 |
| --- | --- | --- |
| `page` | `useState` | 从 0 开始，展示时加 1 |
| `skip` | 渲染时计算 | `page * PAGE_SIZE`，由页码决定 |
| `history.data` | TanStack Query | 当前查询键对应的分页响应 |
| `jobId` | `useState` | 有值时渲染详情，空值时渲染列表 |
| `attempt` | `useState` | 第 9 课中的手动重试次数 |

**调试**　在 `queryFn` 内打断点，点击 Next。比较 A 第一页、A 第二页和 B 第一页的查询键。只改 `setPage` 就能触发对应查询。把 `itemId` 和分页参数都放进键中，可以隔离不同条目、不同页的响应。将 `signal` 交给 SDK，便于组件卸载或翻页时取消旧请求。

先做加载中、错误重试、空列表三种状态，再遍历 `history.data.data`。每行用任务 ID 作为 React 的 `key`。上一页按钮在 `page === 0` 时禁用，下一页按钮在 `skip + PAGE_SIZE >= count` 时禁用。用刚好 5 条和 6 条任务各试一次。

### 5.3 点一行进入第 9 课详情

1. 给 [SummaryDetails.tsx](../../frontend/src/components/Items/SummaryDetails.tsx) 中的 `LiveJob` 加上命名导出。历史页面通过 `import { LiveJob } from "./SummaryDetails"` 复用订阅、重试、409 回退和终态核对。
2. 点击列表行执行 `setJobId(job.id)`。在 `useQuery` 调用之后优先判断 `if (jobId)` 并渲染详情。若查询还没执行，先判断 `isPending` 可能把已选中的详情挡在加载提示后面。所有 Hook 都放在条件返回前。
3. 进入详情时 `enabled: !jobId` 关闭列表自动查询。返回按钮执行 `setJobId(undefined)`，卸载 `LiveJob` 并重新启用原页查询。观察返回时当前页状态如何刷新。关闭整个弹窗时再丢弃页码。
4. 打开 [GenerateSummary.tsx](../../frontend/src/components/Items/GenerateSummary.tsx)，在创建成功回调中保留 `last-created` 的写入，同时让当前 Item 的历史缓存失效。新任务排在最前面，后续页也可能移动，因此失效范围覆盖这个 Item 的所有页。

**三个标识各管什么**　`queryKey` 决定哪份分页数据属于哪个请求，行上的 `key={job.id}` 标识列表元素，详情的 `key` 由任务 ID 和重试次数组成，用于重新挂载订阅组件。

## 6. 自测清单

| 操作 | 预期 |
| --- | --- |
| 普通用户查自己的 A，已有 7 条历史 | 第一页 5 行，第二页 2 行，每页的 `count` 都是 7 |
| 固定数据集，反复翻页 | ID 与第 1 节 SQL 一致，跨页无重复或遗漏 |
| A 取 `skip=7`，另查一条无任务的 Item | 前者 `data=[]`、`count=7`，后者 `count=0`，页面提示空列表 |
| 未登录、其他普通用户、管理员、随机不存在的 UUID | 分别得到 401、403、200、404，后两次使用有效登录身份 |
| 分别传 `skip=-1`、`limit=0`、`limit=51` | 均返回 422 |
| 补充实验，分别传 `skip=9223372036854775807` 和 `skip=9223372036854775808` | 前者返回 200 和空页，后者返回 422 |
| 刷新浏览器，打开 A 的历史，选择第二页两条不同任务 | 每次详情 ID 和所点行一致，返回时仍在第二页 |
| 查看运行中任务后返回列表，或直接关闭 | 旧 SSE 被取消，返回列表时重新取该页状态 |
| 打开一条有详情但没有事件的旧任务 | SSE 返回 409 后展示已保存的详情 |
| A 创建新任务，再打开历史，接着打开 B | A 的第一页更新，B 只展示自己的记录 |
| 模拟列表请求失败再恢复 | 点击 Retry 可加载列表，错误时有明确提示 |

在项目根目录执行以下检查。命令使用项目现有虚拟环境和 npm 依赖。

```powershell
cd backend
..\.venv\Scripts\ruff.exe check app/models.py app/api/routes/items.py
..\.venv\Scripts\ruff.exe format --check app/models.py app/api/routes/items.py
..\.venv\Scripts\mypy.exe app/models.py app/api/routes/items.py
..\.venv\Scripts\ty.exe check app/models.py app/api/routes/items.py
cd ..\frontend
.\node_modules\.bin\tsc.cmd --noEmit -p tsconfig.build.json
..\node_modules\.bin\biome.cmd check src/components/Items/SummaryHistory.tsx src/components/Items/SummaryDetails.tsx src/components/Items/ItemActionsMenu.tsx src/components/Items/GenerateSummary.tsx
```

### 6.1 验收记录

在隔离的 PostgreSQL 中用 7 条同一创建时间的任务复查，前两页分别返回 5 条和 2 条，顺序与 ID 降序一致。最大合法偏移量返回 200 和空页，再加 1 返回 422，后者没有查询任务表。普通列表请求执行 4 次 SELECT。数据库调试日志已关闭，Ruff、mypy、ty、TypeScript 和 Biome 检查通过。

Chrome 联调覆盖刷新后打开历史、从两条不同详情返回第二页、旧任务的 409 回退、新任务排在首页、跨 Item 隔离，以及返回或关闭时取消 SSE。列表出错场景用模拟 500 验证，点击 Retry 后恢复真实请求。

## 7. 功能验收版本

以下按文件列出新增代码和局部改动。SDK 通过第 4 节生成。

### 7.1 backend/app/models.py

放在 `SummaryJobPublic` 下方，复用文件顶部的导入。

```python
class SummaryJobListEntry(SQLModel):
    id: uuid.UUID
    status: str
    progress: int
    created_at: datetime | None


class SummaryJobsPublic(SQLModel):
    data: list[SummaryJobListEntry]
    count: int
```

### 7.2 backend/app/api/routes/items.py

把原有的 typing、fastapi 导入调整为下面两行。

```python
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
```

在原有 `from app.models import (...)` 中加入 `SummaryJobListEntry` 和 `SummaryJobsPublic`。文件末尾新增路由。

```python
@router.get("/{item_id}/summary-jobs", response_model=SummaryJobsPublic)
def read_summary_jobs(
    session: SessionDep,
    current_user: CurrentUser,
    item_id: uuid.UUID,
    skip: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 5,
) -> SummaryJobsPublic:
    item = session.get(Item, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    check_item_access(item, current_user)

    belongs_to_item = SummaryJob.item_id == item_id
    count_statement = (
        select(func.count()).select_from(SummaryJob).where(belongs_to_item)
    )
    count = session.exec(count_statement).one()

    statement = (
        select(
            SummaryJob.id,
            SummaryJob.status,
            SummaryJob.progress,
            SummaryJob.created_at,
        )
        .where(belongs_to_item)
        .order_by(
            col(SummaryJob.created_at).desc().nulls_last(),
            col(SummaryJob.id).desc(),
        )
        .offset(skip)
        .limit(limit)
    )
    rows = session.exec(statement).all()
    return SummaryJobsPublic(
        data=[SummaryJobListEntry.model_validate(row) for row in rows],
        count=count,
    )
```

### 7.3 frontend/src/components/Items/SummaryDetails.tsx

将原来的 `LiveJob` 声明行替换为以下一行。保留已有的函数体及 `SummaryDetails` 默认导出。

```tsx
export function LiveJob({ jobId, onRetry }: LiveJobProps) {
```

### 7.4 frontend/src/components/Items/SummaryHistory.tsx

新文件全文如下。

```tsx
import { useQuery } from "@tanstack/react-query"
import { History } from "lucide-react"
import { useState } from "react"

import { type ItemPublic, ItemsService } from "@/client"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"
import { LiveJob } from "./SummaryDetails"

const PAGE_SIZE = 5

function HistoryContent({ itemId }: { itemId: string }) {
  const [page, setPage] = useState(0)
  const [jobId, setJobId] = useState<string>()
  const [attempt, setAttempt] = useState(0)
  const skip = page * PAGE_SIZE

  const history = useQuery({
    queryKey: ["summary-jobs", "history", itemId, skip, PAGE_SIZE],
    enabled: !jobId,
    retry: false,
    queryFn: async ({ signal }) => {
      const response = await ItemsService.readSummaryJobs({
        path: { item_id: itemId },
        query: { skip, limit: PAGE_SIZE },
        signal,
      })
      return response.data
    },
  })

  if (jobId) {
    return (
      <div className="grid gap-4">
        <Button variant="outline" onClick={() => setJobId(undefined)}>
          Back to history
        </Button>
        <LiveJob
          key={`${jobId}:${attempt}`}
          jobId={jobId}
          onRetry={() => setAttempt((value) => value + 1)}
        />
      </div>
    )
  }

  if (history.isPending) return <p role="status">Loading history…</p>
  if (history.isError) {
    return (
      <div className="grid gap-3">
        <p role="alert">Could not load history.</p>
        <Button variant="outline" onClick={() => void history.refetch()}>
          Retry
        </Button>
      </div>
    )
  }

  const { data: jobs, count } = history.data
  if (count === 0) return <p>No summaries yet.</p>

  return (
    <div className="grid gap-4">
      <ul className="grid min-w-0 gap-2">
        {jobs.map((job) => (
          <li key={job.id}>
            <button
              type="button"
              className="grid w-full gap-1 rounded-md border p-3 text-left hover:bg-accent"
              onClick={() => setJobId(job.id)}
            >
              <span>
                {job.status} · {job.progress}%
              </span>
              <span className="text-sm text-muted-foreground">
                {job.created_at
                  ? new Date(job.created_at).toLocaleString()
                  : "—"}
              </span>
              <span className="font-mono text-xs">{job.id}</span>
            </button>
          </li>
        ))}
      </ul>
      <div className="flex items-center justify-between gap-2">
        <Button
          variant="outline"
          disabled={page === 0}
          onClick={() => setPage((value) => value - 1)}
        >
          Previous
        </Button>
        <span className="text-sm">
          {page + 1} / {Math.ceil(count / PAGE_SIZE)}
        </span>
        <Button
          variant="outline"
          disabled={skip + PAGE_SIZE >= count}
          onClick={() => setPage((value) => value + 1)}
        >
          Next
        </Button>
      </div>
    </div>
  )
}

export default function SummaryHistory({ item }: { item: ItemPublic }) {
  const [open, setOpen] = useState(false)

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <DropdownMenuItem onSelect={(event) => event.preventDefault()}>
          <History />
          Summary History
        </DropdownMenuItem>
      </DialogTrigger>
      <DialogContent className="max-h-[90dvh] grid-rows-[auto_minmax(0,1fr)_auto] sm:max-w-md">
        <DialogHeader className="min-w-0">
          <DialogTitle>Summary History</DialogTitle>
          <DialogDescription className="truncate pr-6">
            {item.title}
          </DialogDescription>
        </DialogHeader>
        <div className="min-h-0 min-w-0 overflow-y-auto py-4 [overflow-wrap:anywhere]">
          {open && <HistoryContent key={item.id} itemId={item.id} />}
        </div>
        <DialogFooter>
          <DialogClose asChild>
            <Button variant="outline">Close</Button>
          </DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
```

### 7.5 frontend/src/components/Items/ItemActionsMenu.tsx

紧接 `SummaryDetails` 的导入加入下列导入。

```tsx
import SummaryHistory from "@/components/Items/SummaryHistory"
```

在菜单内容中放在 `SummaryDetails` 与 `DeleteItem` 之间。

```tsx
<SummaryHistory item={item} />
```

### 7.6 frontend/src/components/Items/GenerateSummary.tsx

在创建成功的 `queryClient.setQueryData(...)` 后、`showSuccessToast(...)` 前加入以下调用。

```tsx
      void queryClient.invalidateQueries({
        queryKey: ["summary-jobs", "history", job.item_id],
      })
```

## 8. 复盘

1. 若新任务插入第一页，为什么第二页的缓存也可能过期？
2. 如果第一页查了 5 条任务，逐条读取 `job.events` 会发生什么？怎样用日志验证？
3. 选中某个历史任务后，为什么切回列表能保留页码，关闭弹窗再打开却回到第一页？

[课程大纲](../../COURSE.md) · [上一课 · React 消费 SSE](09-react-sse.md)
