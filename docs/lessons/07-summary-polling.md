# 第 7 课 · React 自动轮询摘要进度

[课程大纲](../../COURSE.md) · [上一课](06-background-tasks.md) · 功能验收通过

第 6 课的后台任务每隔约 3 秒提交一次进度。现在打开 Summary Details，保持弹窗打开，进度会自动更新。正常任务显示摘要，失败任务保留最后一次已提交的进度。

## 1. 从固定间隔改到按状态轮询

1. 在 [SummaryDetails.tsx](../../frontend/src/components/Items/SummaryDetails.tsx) 中保留 `enabled: isOpen && Boolean(jobId)` 和现有查询键，先加 `refetchInterval: 1000`。在浏览器 Network 面板筛选 `summary-jobs`，观察任务完成后仍然发出的 GET。
2. 把 `useQuery` 改成 `useQuery<SummaryJobPublic>`，让回调里的 `state.data` 有明确类型。将固定间隔换成下面的回调。
3. 在回调第一行打断点。分别查看 `state.status`、`state.fetchStatus`、`state.data?.status` 和 `state.data?.progress`。回调会多次求值，统计 GET 次数时看 Network。

```tsx
    refetchInterval: ({ state }) => {
      if (state.status !== "success") {
        return false
      }

      const status = state.data?.status

      return status === "pending" || status === "running" ? 1000 : false
    },
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: true,
```

对照 Java 的 ScheduledExecutorService，轮询的启停取决于弹窗是否可见、有没有任务 ID、请求状态和任务状态。TanStack Query 管理定时器。首次 GET 由 `enabled` 允许，后续定时 GET 由 `refetchInterval` 控制。

| 查询状态 | 业务状态 | 行为 |
| --- | --- | --- |
| pending | 暂无数据 | 等待首次查询，离线时显示等待网络 |
| success | pending 或 running | 每隔约一秒重新查询 |
| success | success 或 failed | 停止轮询，显示结果或业务错误 |
| error | 缓存中仍可能是 running | 停止轮询，显示上次进度和 Retry |

`retry: false` 控制一次请求失败后的自动重试。定时轮询另有自己的触发条件，所以回调要先检查查询状态。`refetchIntervalInBackground: false` 暂停隐藏标签页中的定时查询。`refetchOnWindowFocus: false` 关闭详情查询在恢复可见时的额外刷新。`refetchOnReconnect: true` 允许恢复网络后刷新过期数据。重新打开弹窗、重连和手动重试都能独立触发 GET。

## 2. 刷新期间保留进度

在 `renderContent` 中先判断无任务 ID，再处理首次加载。已有数据时继续渲染 `JobInfo`，等待网络和错误提示放在下面。故意阻止一次详情请求，比较有缓存和无缓存时的提示。

| 属性 | 调试时观察 |
| --- | --- |
| `isPending` | 当前查询还没有成功数据，且未进入错误状态。禁用的空查询也可能是 pending |
| `isFetching` | 请求正在执行，首次请求与后台刷新都可能为 true |
| `isLoading` | `isPending && isFetching` |
| `isRefetching` | `isFetching && !isPending` |
| `isPaused` | 请求因网络等条件暂停 |

只用 `isFetching` 控制整个弹窗的加载占位会让进度条随轮询闪烁。`staleTime` 管数据多久算过期，浏览器端默认 0。`gcTime` 管没有观察者的查询缓存保留多久，浏览器端默认 5 分钟。轮询间隔单独配置。第 4 课的最近任务 ID 和本课的任务详情有独立的缓存键。

## 3. 验证列表重排后组件身份

打开首行 Alpha 的详情，在另一个标签页新增 Gamma，让列表刷新后 Gamma 排到第一行。表格默认按行索引标识行。React 复用同一位置的菜单时，Props 已经换成 Gamma，原菜单的 `isOpen` 和 `jobId` 却可能仍属于 Alpha。

在 [columns.tsx](../../frontend/src/components/Items/columns.tsx) 的 actions 列给菜单加上 Item ID。行对应的业务记录发生变化时，旧菜单及其详情组件会卸载。`key` 控制组件身份，`queryKey` 控制查询缓存身份。

```tsx
<ItemActionsMenu key={row.original.id} item={row.original} />
```

## 4. 验收与复现

- [ ] 未生成任务时打开详情，GET 数量为 0。创建后重新打开，运行中能看到更新，进度区域持续可见。
- [ ] 用普通标题和 `[fail] 测试` 分别生成。观察 success 100% 和 failed 60%，再等待至少两个轮询周期，确认没有新的定时 GET。
- [ ] 关闭运行中弹窗，等待两个周期。旧请求可能完成，关闭后不再发起周期性请求。重新打开可以读到最新进度。
- [ ] 临时阻止详情 GET。旧进度保留，解除阻止后点 Retry，检查请求仍然使用原任务 ID。恢复到运行中状态后继续轮询。
- [ ] 切到后台标签页再切回，测试断网和恢复。切换两条任务，确保较晚返回的旧响应不会覆盖当前详情。
- [ ] 列表重排后 Alpha 的旧弹窗关闭，Gamma 显示空状态，重新打开 Alpha 能读到原任务 ID。

本课复查使用 Chrome 和模拟接口响应，覆盖了列表重排、暂停、重试、终态和跨行隔离。TypeScript 与 Biome 的 lint 检查通过。若 Windows 上 Biome 只标出行尾的 CRLF，可在编辑器中将文件换行符切换为 LF。

## 5. 本课最终代码

### frontend/src/components/Items/SummaryDetails.tsx

```tsx
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { FileText } from "lucide-react"
import { useState } from "react"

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

const SummaryDetails = ({ item }: SummaryDetailsProps) => {
  const queryClient = useQueryClient()
  const [isOpen, setIsOpen] = useState(false)
  const [jobId, setJobId] = useState<string>()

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

  const query = useQuery<SummaryJobPublic>({
    queryKey: ["summary-jobs", "detail", jobId],
    enabled: isOpen && Boolean(jobId),
    retry: false,

    refetchInterval: ({ state }) => {
      if (state.status !== "success") {
        return false
      }

      const status = state.data?.status

      return status === "pending" || status === "running" ? 1000 : false
    },
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: true,

    queryFn: async ({ signal }) => {
      if (!jobId) {
        throw new Error("Missing job ID")
      }
      const response = await SummaryJobsService.jobsReadSummaryJob({
        path: { job_id: jobId },
        signal,
      })
      return response.data
    },
  })

  const renderContent = () => {
    if (!jobId) {
      return <p>No recent task found. Generate a summary first.</p>
    }
    if (query.isPending && !query.isPaused) {
      return <p role="status">Loading summary details…</p>
    }
    return (
      <div className="grid min-w-0 gap-3">
        {query.data && <JobInfo job={query.data} />}

        {query.isPaused && <p role="status">Waiting for network…</p>}

        {query.isError && !query.isPaused && (
          <div className="grid justify-items-start gap-3">
            <p role="alert">
              {query.data
                ? "Refresh failed. Showing the last known progress."
                : "Could not load summary details."}
            </p>

            <Button
              variant="outline"
              disabled={query.isFetching}
              onClick={() => query.refetch()}
            >
              Retry
            </Button>
          </div>
        )}
      </div>
    )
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
          {renderContent()}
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

### frontend/src/components/Items/columns.tsx

```tsx
import type { ColumnDef } from "@tanstack/react-table"
import { Check, Copy } from "lucide-react"

import type { ItemPublic } from "@/client"
import type { DataTableFeatures } from "@/components/Common/DataTable"
import { Button } from "@/components/ui/button"
import { useCopyToClipboard } from "@/hooks/useCopyToClipboard"
import { cn } from "@/lib/utils"
import { ItemActionsMenu } from "./ItemActionsMenu"

function CopyId({ id }: { id: string }) {
  const [copiedText, copy] = useCopyToClipboard()
  const isCopied = copiedText === id

  return (
    <div className="flex items-center gap-1.5 group">
      <span className="font-mono text-xs text-muted-foreground">{id}</span>
      <Button
        variant="ghost"
        size="icon"
        className="size-6 opacity-0 group-hover:opacity-100 transition-opacity"
        onClick={() => copy(id)}
      >
        {isCopied ? (
          <Check className="size-3 text-green-500" />
        ) : (
          <Copy className="size-3" />
        )}
        <span className="sr-only">Copy ID</span>
      </Button>
    </div>
  )
}

export const columns: ColumnDef<DataTableFeatures, ItemPublic>[] = [
  {
    accessorKey: "id",
    header: "ID",
    cell: ({ row }) => <CopyId id={row.original.id} />,
  },
  {
    accessorKey: "title",
    header: "Title",
    cell: ({ row }) => (
      <span className="font-medium">{row.original.title}</span>
    ),
  },
  {
    accessorKey: "description",
    header: "Description",
    cell: ({ row }) => {
      const description = row.original.description
      return (
        <span
          className={cn(
            "max-w-xs truncate block text-muted-foreground",
            !description && "italic",
          )}
        >
          {description || "No description"}
        </span>
      )
    },
  },
  {
    id: "actions",
    header: () => <span className="sr-only">Actions</span>,
    cell: ({ row }) => (
      <div className="flex justify-end">
        <ItemActionsMenu key={row.original.id} item={row.original} />
      </div>
    ),
  },
]
```

---

[课程大纲](../../COURSE.md)　·　[上一课 · 第 6 课](06-background-tasks.md)　·　[下一课 · 第 8 课](08-summary-events.md)
