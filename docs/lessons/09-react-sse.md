# 第 9 课 · 在 React 中消费 SSE 事件流

[课程大纲](../../COURSE.md) · [第 8 课](08-summary-events.md) · 功能验收通过

打开一条正在执行的任务，观察正文随进度逐段变长。在收到第 3 条事件后断网，恢复时从第 4 条开始。关闭弹窗或切换任务，旧请求和重连计时器都应结束。最后用一次 GET 核对任务结果。

**先做第 1～5 节，再对照第 6 节完整代码。** 本课新增 [summaryStream.ts](../../frontend/src/components/Items/summaryStream.ts)，修改 [SummaryDetails.tsx](../../frontend/src/components/Items/SummaryDetails.tsx) 与 [summary_tasks.py](../../backend/app/summary_tasks.py)。沿用现有的 `SummaryEvent`、`SummaryJobPublic`、SDK 和 Zod，所有修改由你手写。

## 1. 用两条事件设计页面行为

第 8 课的每条 `data` 都是完整任务快照，`result` 到成功时才赋值。先让后端在 30%、60%、90% 时也写入当前已经生成的文字。假设两条事件依次携带下面的内容。

```text
id: 3
event: running
data: {"id":"J1","item_id":"A","status":"running","progress":30,"result":"模拟摘要：报销"}

id: 4
event: running
data: {"id":"J1","item_id":"A","status":"running","progress":60,"result":"模拟摘要：报销期限十天"}

```

示例中的 ID 为简写。第 4 条已经包含第 3 条的文字，页面执行 `setJob(next)` 覆盖上一份快照。若执行 `prev + next.result`，屏幕上会出现两次「模拟摘要：报销」。以后上游只发送新片段时，再根据对应协议拼接。

### 1.1 在领取任务时固定输入

在 [run_summary_job](../../backend/app/summary_tasks.py) 的第一个事务中，放到 `pending` 判断之后、更新到 `running` 之前。把输入保存为普通字符串，后续阶段不必反复读取正文。保持第 8 课的任务模拟失败规则。

```python
        item = job.item
        if item is None:
            return
        text = item.description or item.title
        full_summary = f"模拟摘要：{text[:80]}"
```

### 1.2 在每次写事件之前生成一段正文

保留进度循环、`[fail]` 判断和异常事务。把循环里原先从 `if progress == 100:` 到同一事务最后的 `append_event` 替换为下面的代码。

```python
                end = len(full_summary) * progress // 100
                job.result = full_summary[:end]
                if progress == 100:
                    job.error = None
                    job.status = "success"

                append_event(session, job)
```

`//` 是 Python 的向下取整除法。30%、60%、90%、100% 各自取完整摘要的一段前缀。第 8 课的成功任务仍有 6 条事件，失败任务最后一条仍清空 `result`。这是模拟逐段输出，第 12 课再接真实模型。

**断点**　运行新的普通任务，停在循环内的 `append_event`。检查 `progress`、`end`、`job.result`。在第 8 课的 curl 窗口查看同一任务，确认每一条快照只包含当前前缀。旧任务的历史事件保留原始内容，练习时请创建新任务。

## 2. 用带认证的 Fetch 读取字节

在 Items 组件目录新建 `summaryStream.ts`。先在浏览器里读到第一个数据块，再写分帧逻辑。可以对照 Java 的 `HttpClient`、`InputStream` 和 `InputStreamReader`。

1. 从 [main.tsx](../../frontend/src/main.tsx) 找到 `VITE_API_URL` 与 `access_token`。原生 Fetch 独立构造请求头，加入 `Authorization: Bearer …` 和 `Accept: text/event-stream`。将令牌保留在请求头里。浏览器原生 EventSource 构造参数没有自定义 Authorization 入口，本课手写 Fetch。
2. URL 沿用第 8 课的 `/api/v1/summary-jobs/{job_id}/events?after=0`。检查 `response.ok`、Content-Type 和 `response.body`。Fetch 接收到 403、409 或 500 时也可以正常返回 Response 对象。
3. 通过 `getReader()` 逐块读取。`await reader.read()` 的返回值包含 `value` 和 `done`。把断点设在这里，观察同一个请求如何多次到达断点。直接读取 `response.text()` 会等到响应结束才取得完整字符串。
4. 使用一个 `TextDecoder` 实例处理本次连接的所有字节块。每次传 `{ stream: true }`，让解码器持有不完整的 UTF-8 字节。连接中断时丢弃本次未完成的帧，从最后完整处理的位置重连。

## 3. 理解两种不同的分块

```text
网络块 1   id: 3\r\nevent: run
网络块 2   ning\r\ndata: {"id":"J1", ...}\r\n\r
网络块 3   \nid: 4\nevent: running\ndata: ...\n\n
```

- **字节到字符**　一个中文字可能分布在两次 `read()` 中。由同一个 `TextDecoder` 保存半个字符的字节。
- **字符到事件**　`buffer` 保存还没有换行的半行，`lines` 保存已有完整行但还没有空行的事件。每次 `split(/\r?\n/)` 后用 `pop()` 取回末尾残片，遇到空行才调用 `parseFrame`。这样也能处理一次收到多条事件的情况。
- **事件到业务对象**　忽略以 `:` 开头的注释行。按第一个冒号拆开字段名与值，避免切坏 JSON 内的冒号。多行 `data` 用换行拼接后再解析。用 Zod 验证后端快照，核对任务 ID、事件名与状态。课程解析器面向本项目的 LF、CRLF 和正整数序号。
- **生成器**　Python 的 `yield ServerSentEvent(...)` 和 TypeScript 的 `async function*` 都可以逐条产出数据。`yield* readFrames(...)` 将内层生成器的数据继续交给调用方。外层通过 `for await...of` 逐条处理。

**实验**　用 `new TextEncoder().encode(...)` 编码一条含中文和 emoji 的 SSE 文本。构造 `ReadableStream`，第一次在中文的 UTF-8 编码中间切开，第二次在最后一个空行前切开。每组都应只得到一条完整事件。再去掉最后一个空行，确认半条消息不会推进游标。

## 4. 将流绑定到 React 组件生命周期

### 4.1 修改 SummaryDetails

1. 保留 `useQueryClient` 和 `handleOpenChange`，打开时读取第 4 课写下的 `last-created` 任务 ID。移除本组件中第 7 课的 `useQuery` 轮询与旧的 `renderContent`。将 `useEffect` 加入 React 导入。
2. 在 `SummaryDetails` 中声明 `const [attempt, setAttempt] = useState(0)`。新增 `LiveJob` 子组件，接收任务 ID 和手动重试回调 `onRetry`。用任务 ID 和重试次数组成 `key`，切换任务或手动重试时创建新实例。只在弹窗打开且存在 ID 时挂载，关闭即卸载。
3. 在 `JobInfo` 中加上 `running` 且存在 `result` 时的正文展示。`success` 显示最终结果，`failed` 显示失败原因。使用 `whitespace-pre-wrap` 保留正文换行。

```tsx
{isOpen &&
  (jobId ? (
    <LiveJob
      key={`${jobId}:${attempt}`}
      jobId={jobId}
      onRetry={() => setAttempt((value) => value + 1)}
    />
  ) : (
    <p>No recent task found. Generate a summary first.</p>
  ))}
```

### 4.2 用 useEffect 管理外部资源

把一次订阅理解为 Java 中需要关闭的资源。组件挂载时创建 `AbortController`，请求 SSE 和最终详情都传入同一个 `signal`。Effect 返回的清理函数同时终止请求和取消重连计时器。每个异步操作完成后检查是否已经取消。开发环境中项目启用了 StrictMode，可能看到一次立刻被取消的请求，验收时观察同一任务持续活跃的连接数。

```tsx
useEffect(() => {
  const controller = new AbortController()
  // 在此作用域内定义 connect、after、retries、timer
  void connect()
  return () => {
    controller.abort()
    window.clearTimeout(timer)
  }
}, [jobId])
```

这是结构示意，完整变量定义见第 6 节。Effect 本身同步返回清理函数，内部 `connect` 执行异步读取。进度变化会触发渲染，把 `job` 放进依赖数组会导致每条事件都重新连接。

### 4.3 断线、去重和结束

| 收到的内容 | 操作 |
| --- | --- |
| `seq <= after` | 已处理过，跳过 |
| `seq === after + 1` | 接纳快照，安排更新页面，推进 after |
| `seq > after + 1` | 出现缺口，退出本次读取，从原游标重连 |
| 未收到终态就 EOF、网络错误、5xx | 保留上次结果，分别等 1、2、4 秒后重试。连续三次重连仍无进展则提示手动 Retry |
| 401、403、404、422 | 停止自动重连并提示。检查登录、权限、任务及游标 |
| 409 | 历史任务缺少事件，改用一次详情 GET |
| success 或 failed | 结束读取，用 SDK 请求一次详情，核对状态、进度、正文、错误，最终显示详情结果 |

`after` 是本次挂载中的局部变量，自动重连复用它。手动 Retry 或重新打开弹窗会从 0 回放，完整快照覆盖保证文字不累加。第 4 课的最近任务 ID 存在内存里，刷新整个页面可能无法找回 ID。第 10 课会从服务端查询历史。

## 5. 边写边验收

1. 通过 Items 菜单创建新任务，立刻打开详情。Network 中筛选 `summary-jobs`，应看到一次创建 POST、一条持续接收的 `events?after=0`，终态后一次 GET 核对详情。
2. 在 `readFrames` 的 `reader.read()` 后观察字节数量，在 `parseFrame` 里看 `id` 和 `data`。一次网络读取可能得到半条、多条或仅心跳。
3. 在 `after = seq` 设置条件断点 `seq === 3`。让这次赋值完成，再用 DevTools Offline 制造一次断网并尽快恢复。若浏览器保留了现有连接，可在调试时临时加一行 `if (seq === 3) break`，放在 `after = seq` 后，验证提前结束后的重连请求是 `after=3`，练习后删除该行。
4. 标题以 `[fail]` 开头的任务应以 failed 60% 结束，只发一次核对 GET。第 8 课以前的终态任务若返回 409，应能显示保存的详情。
5. 自动重连倒计时中关闭弹窗，等待大于 4 秒，旧请求不会重启。切换两条 Item，检查所有事件的 `job.id` 与当前任务一致。
6. 在 `frontend` 目录执行静态检查。

```powershell
.\node_modules\.bin\tsc.cmd --noEmit -p tsconfig.build.json
..\node_modules\.bin\biome.cmd check src/components/Items/summaryStream.ts src/components/Items/SummaryDetails.tsx
```

### 5.1 功能验收记录

- Chrome 通过页面创建任务，连接 FastAPI 和独立 PostgreSQL schema。成功任务在第 3 条事件后人为结束响应，浏览器携带 `after=3` 恢复。数据库进度依次为 0、10、30、60、90、100，各阶段正文与预期前缀一致。`[fail]` 任务以 60% 失败并清空正文。两条任务各请求一次详情。
- 对同一组含中文、emoji、多行 data、心跳及未完成尾帧的数据，分别使用 LF 和 CRLF，验证了 778 种两段切分和两组逐字节输入。
- 在 Chrome 中模拟重复事件、序号缺口、详情与终态不一致、409、403 和 503。连续 503 时依次约等 1、2、4 秒重连。手动 Retry 从 0 开始，切换任务后显示对应正文，倒计时中关闭弹窗并等待 4.3 秒，旧请求未重启。

### 5.2 手动 Retry 和 Effect 的依赖

`LiveJob` 中的按钮用 `onClick={onRetry}` 通知父组件递增 `attempt`。假设任务 ID 是 J1，第一次点击后，`key` 从 `J1:0` 变成 `J1:1`。React 卸载旧组件，执行清理函数，再为新组件初始化 `job`、`notice` 和 `failed`。Effect 只依赖 `jobId`，在新组件挂载时从 `after=0` 开始订阅。

在清理函数和 `connect()` 入口打断点。先模拟 403，恢复接口后点击 Retry，确认旧连接已取消、新请求携带 `after=0`。再在第 3 条事件后断流，观察自动重连复用同一个组件实例，携带 `after=3`。

## 6. 功能验收版本

### backend/app/summary_tasks.py

```python
import logging
import time
import uuid

from sqlmodel import Session

from app.core.db import engine
from app.models import SummaryJob, get_datetime_utc
from app.summary_events import append_event

logger = logging.getLogger(__name__)


def run_summary_job(job_id: uuid.UUID) -> None:
    with Session(engine) as session, session.begin():
        job = session.get(SummaryJob, job_id, with_for_update=True)

        if job is None or job.status != "pending":
            return

        item = job.item
        if item is None:
            return
        text = item.description or item.title
        full_summary = f"模拟摘要：{text[:80]}"

        job.status = "running"
        job.progress = 10
        job.updated_at = get_datetime_utc()
        append_event(session, job)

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

                end = len(full_summary) * progress // 100
                job.result = full_summary[:end]
                if progress == 100:
                    job.error = None
                    job.status = "success"

                append_event(session, job)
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

            append_event(session, job)
```

### frontend/src/components/Items/summaryStream.ts

```ts
import { z } from "zod"

const snapshot = z.object({
  id: z.string(),
  item_id: z.string(),
  status: z.enum(["pending", "running", "success", "failed"]),
  progress: z.number().int().min(0).max(100),
  result: z.string().nullish(),
  error: z.string().nullish(),
  created_at: z.string().nullish(),
  updated_at: z.string().nullish(),
})

export class StreamError extends Error {
  constructor(
    message: string,
    readonly status?: number,
  ) {
    super(message)
  }
}

function parseFrame(lines: string[], jobId: string) {
  let id = ""
  let event = ""
  const data: string[] = []

  for (const line of lines) {
    if (line.startsWith(":")) continue
    const split = line.indexOf(":")
    if (split < 0) continue
    const field = line.slice(0, split)
    const value = line.slice(split + 1).replace(/^ /, "")
    if (field === "id") id = value
    if (field === "event") event = value
    if (field === "data") data.push(value)
  }

  if (!data.length) return
  const seq = Number(id)
  if (!Number.isSafeInteger(seq) || seq < 1) {
    throw new StreamError("Invalid event ID")
  }
  const job = snapshot.parse(JSON.parse(data.join("\n")))
  if (job.id !== jobId || job.status !== event) {
    throw new StreamError("Unexpected job or status")
  }
  return { seq, job }
}

export async function* readFrames(
  body: ReadableStream<Uint8Array>,
  jobId: string,
) {
  const reader = body.getReader()
  const decoder = new TextDecoder("utf-8", { fatal: true })
  let buffer = ""
  let lines: string[] = []

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) return

      buffer += decoder.decode(value, { stream: true })
      const parts = buffer.split(/\r?\n/)
      buffer = parts.pop() ?? ""

      for (const line of parts) {
        if (line !== "") {
          lines.push(line)
          continue
        }
        const frame = parseFrame(lines, jobId)
        lines = []
        if (frame) yield frame
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}

export async function* subscribe(
  jobId: string,
  after: number,
  signal: AbortSignal,
) {
  const token = localStorage.getItem("access_token")
  if (!token) throw new StreamError("Please sign in", 401)

  const base = import.meta.env.VITE_API_URL ?? ""
  const path = `/api/v1/summary-jobs/${jobId}/events?after=${after}`
  const response = await fetch(base + path, {
    headers: {
      Accept: "text/event-stream",
      Authorization: `Bearer ${token}`,
    },
    signal,
  })

  if (!response.ok) {
    throw new StreamError(`HTTP ${response.status}`, response.status)
  }
  const type = response.headers.get("content-type") ?? ""
  if (!response.body || !type.startsWith("text/event-stream")) {
    throw new StreamError("Expected an event stream")
  }
  yield* readFrames(response.body, jobId)
}
```

### frontend/src/components/Items/SummaryDetails.tsx

```tsx
import { useQueryClient } from "@tanstack/react-query"
import { FileText } from "lucide-react"
import { useEffect, useState } from "react"

import {
  type ItemPublic,
  type SummaryJobPublic,
  SummaryJobsService,
} from "@/client"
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

import { StreamError, subscribe } from "./summaryStream"

interface SummaryDetailsProps {
  item: ItemPublic
}

interface JobInfoProps {
  job: SummaryJobPublic
}

function JobInfo({ job }: JobInfoProps) {
  return (
    <div className="grid min-w-0 gap-4">
      <div>
        <p className="text-sm font-medium">Job ID</p>
        <p className="text-muted-foreground">{job.id}</p>
      </div>
      <div>
        <p className="text-sm font-medium">Status</p>
        <p>{job.status}</p>
      </div>
      <label>
        Progress: {job.progress}%
        <progress className="block w-full" value={job.progress} max={100} />
      </label>
      <div>
        <p className="text-sm font-medium">Created At</p>
        <p className="text-muted-foreground">
          {job.created_at ? new Date(job.created_at).toLocaleString() : "—"}
        </p>
      </div>
      {job.status === "pending" && <p>Waiting to start…</p>}
      {job.status === "running" && <p>Generating summary…</p>}
      {job.status === "running" && job.result && (
        <p className="whitespace-pre-wrap">{job.result}</p>
      )}
      {job.status === "success" && (
        <div>
          <p className="text-sm font-medium">Summary</p>
          <p className="whitespace-pre-wrap">{job.result || "No summary"}</p>
        </div>
      )}
      {job.status === "failed" && (
        <p className="text-destructive whitespace-pre-wrap">
          {job.error || "Summary generation failed."}
        </p>
      )}
    </div>
  )
}

interface LiveJobProps {
  jobId: string
  onRetry: () => void
}

function LiveJob({ jobId, onRetry }: LiveJobProps) {
  const [job, setJob] = useState<SummaryJobPublic>()
  const [notice, setNotice] = useState("")
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let after = 0
    let retries = 0
    let timer: number | undefined

    async function checkDetail(last?: SummaryJobPublic) {
      const { data } = await SummaryJobsService.jobsReadSummaryJob({
        path: { job_id: jobId },
        signal,
      })
      if (signal.aborted) return
      setJob(data)
      if (!last) {
        setNotice("No event history. Showing saved details.")
      } else if (
        data.status !== last.status ||
        data.result !== last.result ||
        data.progress !== last.progress ||
        data.error !== last.error
      ) {
        setNotice("Stream and details differ. Showing saved details.")
      } else {
        setNotice("")
      }
    }

    function showError(message: string) {
      if (signal.aborted) return
      setNotice(message)
      setFailed(true)
    }

    async function connect() {
      let terminal: SummaryJobPublic | undefined
      try {
        for await (const { seq, job: next } of subscribe(
          jobId,
          after,
          signal,
        )) {
          if (signal.aborted) return
          if (seq <= after) continue
          if (seq !== after + 1) break

          setJob(next)
          setNotice("")
          after = seq
          retries = 0
          if (next.status === "success" || next.status === "failed") {
            terminal = next
            break
          }
        }
      } catch (error) {
        if (signal.aborted) return
        if (error instanceof StreamError && error.status === 409) {
          await checkDetail().catch(() => showError("Could not load details."))
          return
        }
        if (error instanceof StreamError && (error.status ?? 0) < 500) {
          showError(error.message)
          return
        }
        if (!(error instanceof TypeError || error instanceof StreamError)) {
          showError("Invalid event data.")
          return
        }
      }

      if (signal.aborted) return
      if (terminal) {
        await checkDetail(terminal).catch(() =>
          showError("Could not verify details."),
        )
        return
      }

      if (retries >= 3) {
        showError("Stream interrupted.")
        return
      }
      const delay = 1000 * 2 ** retries
      retries += 1
      setNotice("Reconnecting…")
      timer = window.setTimeout(() => void connect(), delay)
    }

    void connect()
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [jobId])

  return (
    <div className="grid min-w-0 gap-3">
      {job && <JobInfo job={job} />}
      {!job && !notice && <p role="status">Connecting…</p>}
      {notice && <p role={failed ? "alert" : "status"}>{notice}</p>}
      {failed && (
        <Button variant="outline" onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  )
}

const SummaryDetails = ({ item }: SummaryDetailsProps) => {
  const queryClient = useQueryClient()
  const [isOpen, setIsOpen] = useState(false)
  const [jobId, setJobId] = useState<string>()
  const [attempt, setAttempt] = useState(0)

  const handleOpenChange = (open: boolean) => {
    if (open) {
      const id = queryClient.getQueryData<string>([
        "summary-jobs",
        "last-created",
        item.id,
      ])
      setJobId(id)
    }
    setIsOpen(open)
  }

  return (
    <Dialog open={isOpen} onOpenChange={handleOpenChange}>
      <DialogTrigger asChild>
        <DropdownMenuItem onSelect={(event) => event.preventDefault()}>
          <FileText />
          Summary Details
        </DropdownMenuItem>
      </DialogTrigger>
      <DialogContent className="max-h-[90dvh] grid-rows-[auto_minmax(0,1fr)_auto] sm:max-w-md">
        <DialogHeader className="min-w-0">
          <DialogTitle>Summary Details</DialogTitle>
          <DialogDescription className="truncate pr-6">
            {item.title}
          </DialogDescription>
        </DialogHeader>
        <div className="min-h-0 min-w-0 overflow-y-auto py-4 [overflow-wrap:anywhere]">
          {isOpen &&
            (jobId ? (
              <LiveJob
                key={`${jobId}:${attempt}`}
                jobId={jobId}
                onRetry={() => setAttempt((value) => value + 1)}
              />
            ) : (
              <p>No recent task found. Generate a summary first.</p>
            ))}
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

export default SummaryDetails
```

## 7. 复盘

如果已处理到 3，下一次连接却先收到 3、5，应丢弃重复的 3，发现缺失 4 后再次携带 `after=3` 请求。试着解释游标为什么要在完整帧校验和接纳之后推进，以及为什么仍需要最后一次详情核对。

进一步阅读可查阅 [SSE 协议和事件流格式](https://html.spec.whatwg.org/multipage/server-sent-events.html)、[Fetch 流式读取](https://developer.mozilla.org/en-US/docs/Web/API/Fetch_API/Using_Fetch) 和 [React useEffect](https://react.dev/reference/react/useEffect)。

[课程大纲](../../COURSE.md) · [上一课 · 第 8 课](08-summary-events.md)
