# 第 5 课 · 用 useQuery 展示最近一次摘要任务

[第 4 课](04-create-mutation.md) · 前端 · 已通过验收

在同一行的 **Generate Summary** 和 **Delete** 之间加入 **Summary Details**。打开详情时，先根据当前 Item 找最近创建的任务 ID，再用第 2 课的 GET 读取任务。完成后，用户能看到任务 ID、状态、进度和创建时间。

手写时可以先完成 `JobInfo`、`handleOpenChange` 和 `useQuery`，再把渲染分支接入弹窗。检查页面时，以接口响应和实际显示的字段一一对应为准。

## 1. 把三个状态放在合适的位置

| 需要回答的问题 | 保存位置 | 生命周期 |
| --- | --- | --- |
| 弹窗打开了吗？ | `useState(false)` | 当前组件 |
| 这一次打开要查哪条任务？ | `useState<string>()` 中的 `jobId` | 每次打开时从最近任务映射重新读取 |
| 任务目前是什么状态？ | `useQuery` 的 `query.data` | 按详情查询键缓存，由服务器返回 |

想象同一个 QueryClient 中存着两组条目。第一组类似 `Map<ItemId, JobId>`，由第 4 课写入。第二组类似 `Map<JobId, SummaryJobPublic>`，由 GET 填充。

```text
["summary-jobs", "last-created", "A"] → "J3"
["summary-jobs", "last-created", "B"] → "J2"

["summary-jobs", "detail", "J1"] → { id: "J1", item_id: "A", ... }
["summary-jobs", "detail", "J2"] → { id: "J2", item_id: "B", ... }
["summary-jobs", "detail", "J3"] → { id: "J3", item_id: "A", ... }
```

这里用字母简写 UUID。A 第二次生成后，查找入口从 J1 变成 J3。即使 J1 的请求很晚才返回，也只对应 J1 的详情键。`last-created` 保存在当前页面的内存里，刷新页面或缓存回收后可能丢失。第 10 课会用服务端历史接口支持重新查找。

## 2. 按顺序接入组件

1. 在 [行菜单](../../frontend/src/components/Items/ItemActionsMenu.tsx) 中传入 `item`。新建 `SummaryDetails.tsx`，复用第 3 课的受控 Dialog 和菜单项。打开详情时直接读取当前行标题。
2. 在 `handleOpenChange(true)` 内调用 `getQueryData<string>`。它只同步读取一次缓存，后续写入不会自动更新这次读到的值，因此每次打开都要重读。即使返回 `undefined` 也执行 `setJobId(id)`，这样旧值就能被清掉。
3. 在组件顶层调用 `useQuery`。用 `enabled: isOpen && Boolean(jobId)` 控制自动查询。把 ID 放到 `queryKey`，再在 `queryFn` 内判断一次 ID，让 TypeScript 确认路径参数为字符串。`retry: false` 让失败状态立即可见。
4. 使用生成文件里的 `SummaryJobsService.jobsReadSummaryJob`。传 `path.job_id` 和 `signal`，让查询库发出的取消信号可以传到 HTTP 客户端。关闭弹窗会禁用自动查询，已有请求能否被取消还取决于观察者和请求状态。用不同的详情键隔离结果。
5. 写 `renderContent` 并在 `DialogContent` 的中间区域调用它。仅声明 `JobInfo` 时，网络面板可以看到 200，但 React 还没有收到要渲染的 `<JobInfo job={query.data} />`。
6. 在 `JobInfo` 内直接显示 `job.progress`，给原生 `progress` 设置 `max={100}`。0 是有效进度，`job.progress || "—"` 会把它误判为空。时间字段先判空，再转本地时间。摘要用 `whitespace-pre-wrap` 保留换行。

## 3. 分清查询状态和业务状态

| 条件 | 页面表现 | 怎么复现 |
| --- | --- | --- |
| `!jobId` | 提示先生成，0 次 GET | 刷新后直接打开详情 |
| `query.isPaused` | 等待网络 | 先生成，保持页面，切换 Offline 后首次查详情 |
| `query.isPending` 且正在发请求 | 正在加载 | 首次查询前选择慢速网络 |
| `query.isError` | 读取失败，显示 Retry | 临时阻止 GET URL，解除后点 Retry |
| GET 200，`job.status === "pending"` | 等待执行、0% | 使用本课后端创建任务 |
| GET 200，`running` 或 `success` | 进度或摘要正文 | 第 6 课启动执行器后复测 |
| GET 200，`failed` | 显示 `job.error` | 第 6 课模拟任务执行失败 |

没有 ID 时禁用的查询也可能处在 `pending`，所以先处理空 ID 和暂停状态。`query.refetch()` 只重新读取原任务。即使任务业务状态为 `failed`，也可能已经成功查到了这条记录。此时查看失败原因即可。

## 4. 断点与验收

1. 在第 4 课 `setQueryData` 之后和本课 `setJobId(id)` 之前各停一次。比较两个键的每一段，确认两次得到的任务 UUID 相同。在 `setJobId` 的下一行看到旧的 `jobId` 是正常的，当前事件处理器持有本轮渲染的值。到下一次渲染或 `queryFn` 中看新值。
2. 首次打开已生成的 A，Network 里应有 `GET /api/v1/summary-jobs/{job_id}`。断在 `return response.data`，逐项比对 `id`、`item_id`、`status`、`progress` 和时间。确认显示 `pending`、`0%`，再关闭。当前阶段手动重新打开查看，定时轮询在第 7 课接入。
3. 依次为 A、B 创建任务，在慢速网络下打开 A，马上关闭并查看 B。核对 B 的标题与任务 ID。再为 A 生成一次，确认详情指向 A 的新 ID。
4. 只阻止详情 GET，触发读取失败。解除阻止后点 Retry，确认使用相同 ID 再发 GET，创建请求数保持不变。401 和 403 会进入 [全局登录处理](../../frontend/src/main.tsx)，可用请求阻止来练习普通失败分支。
5. 将视口缩到 375 像素宽，用长标题测试，检查关闭按钮始终可达。第 6 课有长摘要后再验证正文滚动。
6. 从 `frontend` 目录运行下面两条命令。若出现 `JobInfo is declared but its value is never read`，优先检查成功分支是否引用了组件。

```powershell
.\node_modules\.bin\tsc.cmd --noEmit -p tsconfig.build.json
..\node_modules\.bin\biome.cmd check src/components/Items/SummaryDetails.tsx src/components/Items/ItemActionsMenu.tsx
```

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

  const query = useQuery({
    queryKey: ["summary-jobs", "detail", jobId],
    enabled: isOpen && Boolean(jobId),
    retry: false,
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
    if (query.isPaused) {
      return <p role="status">Waiting for network…</p>
    }
    if (query.isPending) {
      return <p role="status">Loading summary details…</p>
    }
    if (query.isError) {
      return (
        <div className="grid justify-items-start gap-3">
          <p role="alert">Could not load summary details.</p>
          <Button
            variant="outline"
            disabled={query.isFetching}
            onClick={() => query.refetch()}
          >
            Retry
          </Button>
        </div>
      )
    }
    return <JobInfo job={query.data} />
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

### frontend/src/components/Items/ItemActionsMenu.tsx

```tsx
import { EllipsisVertical } from "lucide-react"
import { useState } from "react"

import type { ItemPublic } from "@/client"
import SummaryDetails from "@/components/Items/SummaryDetails"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import DeleteItem from "../Items/DeleteItem"
import EditItem from "../Items/EditItem"
import GenerateSummary from "../Items/GenerateSummary"

interface ItemActionsMenuProps {
  item: ItemPublic
}

export const ItemActionsMenu = ({ item }: ItemActionsMenuProps) => {
  const [open, setOpen] = useState(false)

  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon">
          <EllipsisVertical />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <EditItem item={item} onSuccess={() => setOpen(false)} />
        <GenerateSummary item={item} onSuccess={() => setOpen(false)} />
        <SummaryDetails item={item} />
        <DeleteItem id={item.id} onSuccess={() => setOpen(false)} />
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
```

**复盘**　打开详情时若能拿到正确的任务 ID，GET 也返回 200，但弹窗只显示 Item 标题，沿 `response.data → query.data → renderContent() → JobInfo` 逐段检查。首次加载时能看到 0% 和等待提示，就已经把创建、查询和展示串起来了。

---

[课程大纲](../../COURSE.md)　·　[上一课 · 第 4 课](04-create-mutation.md)　·　[下一课 · 第 6 课](06-background-tasks.md)
