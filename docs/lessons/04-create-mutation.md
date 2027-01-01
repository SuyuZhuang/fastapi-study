# 第 4 课 · 用 useMutation 提交摘要任务

[第 3 课](03-summary-dialog.md) · 前后端联调 · 代码基准 `c14df9f`

把上节课 `handleGenerate` 里的日志换成真正的 POST。用户点一次确认，浏览器提交当前行的 `item.id`。服务端返回 201 后，页面提示创建成功，保存 `job.id` 并关闭弹窗和菜单。请求失败时用户可以直接重试。

## 1. 从后端契约生成客户端

项目已经提交生成结果。复现生成过程时，启动第 2 课的后端，打开 [OpenAPI JSON](http://localhost:8000/api/v1/openapi.json)，搜索 `create_summary_job` 和 `read_summary_job`。确认两个接口都存在，再从根目录的新 PowerShell 窗口执行以下命令。

```powershell
Set-Location frontend
Invoke-WebRequest -Uri "http://localhost:8000/api/v1/openapi.json" -OutFile ".\openapi.json"
npm run generate-client
git diff --stat -- src/client
```

[生成配置](../../frontend/openapi-ts.config.ts) 读取当前目录的 `openapi.json`，按标签生成静态 Service 方法。对照 Java 的 OpenAPI 客户端生成流程，先修改服务端契约，随后重新生成并检查变更。

| 到哪里看 | 找哪个符号 | 核对什么 |
| --- | --- | --- |
| [types.gen.ts](../../frontend/src/client/types.gen.ts) | `SummaryJobPublic` | Python UUID 在 JSON 里是字符串，可空字段要处理 null |
| [sdk.gen.ts](../../frontend/src/client/sdk.gen.ts) | `ItemsService.createSummaryJob` | POST 参数放在 `path.item_id`，返回 201 |
| 同一个 SDK 文件 | `SummaryJobsService.jobsReadSummaryJob` | 第 5 课使用 `path.job_id`，返回 200 |
| [index.ts](../../frontend/src/client/index.ts) | 两个 Service 和 DTO | 组件可以从 `@/client` 统一导入 |
| [main.tsx](../../frontend/src/main.tsx) | `client.setConfig` | 从 `VITE_API_URL` 取地址，从本地存储读取登录令牌 |

**为什么方法名里多了 jobs？** [FastAPI 入口](../../backend/app/main.py) 把首个 tag 和路由函数名拼为 `summary-jobs-read_summary_job`。生成配置的 `name.replace(/^[^-]*-/, "")` 去掉第一段 `summary-`，余下的名称经驼峰转换成为 `jobsReadSummaryJob`。写调用时以生成的定义为准。

## 2. 先跑通一次成功提交

1. 沿用 [上一课的行菜单](03-summary-dialog.md)。在 `GenerateSummary` 中声明 `createSummaryJob(itemId: string)`，用 `await` 等待 SDK，返回 `response.data`。对照 Java，调用方最终关心的是 `SummaryJobPublic`，HTTP 状态码和响应头留在外层响应里。
2. 在组件顶层调用 `useMutation`，将这个异步函数交给 `mutationFn`。点击时执行 `mutation.mutate(item.id)`。创建动作由用户触发，渲染组件时只注册回调。
3. 在 `onSuccess(job)` 处打断点。核对 `job.item_id === item.id`。把 `job.id` 写入 `["summary-jobs", "last-created", job.item_id]`，再提示用户并关掉弹窗，最后调用来自父组件的 `onSuccess()` 关闭菜单。
4. 在 [错误处理函数](../../frontend/src/utils.ts) 处打断点。`handleError.bind(showErrorToast)` 将 Toast 函数绑定为 `this`，TanStack Query 调用回调时，第一个参数仍是错误对象。SDK 配置了 `throwOnError: true`，HTTP 失败会进入错误分支。

这里有两个同名的 `onSuccess`。外层配置项接收服务器回包，里面那次无参调用通知父组件。类比 `CompletableFuture`，`mutationFn` 发起异步工作，`onSuccess` 和 `onError` 分别处理成功与失败，`onSettled` 收尾。

## 3. 复现并解决快速双击

在 DevTools 的 Network 里选择慢速网络，把断点放到 `handleGenerate`。假设第一次点击已经调用 `mutate`，React 还没把按钮禁用状态渲染到页面。这个间隔里如果又有一次点击，两次调用都可能读到旧的渲染状态。

| 机制 | 何时生效 | 负责的事 |
| --- | --- | --- |
| `submittingRef.current` | 赋值立即生效，跨渲染保存 | 第二次进入点击回调时立即返回，`onSettled` 释放 |
| `mutation.isPending` | 新的渲染反映请求状态 | [LoadingButton](../../frontend/src/components/ui/loading-button.tsx) 展示加载并禁用，取消按钮禁用，弹窗拦截关闭 |
| `retry: false` | 本次请求报错时 | 把重试决定交给用户 |
| `networkMode: "always"` 与 `timeout: 60000` | 触发请求时 | 断网时仍尝试发送并可进入错误回调，Axios 超时单位为毫秒 |

`useRef` 适合保存一次组件实例内即时读写的标记。多标签页或「后端提交成功但响应丢失」仍可能产生多个任务。第 11 课会继续处理服务端幂等。

## 4. 联调验收

1. 打开 Network，筛选 `summary-jobs`。取消一次应有 0 个 POST。再确认一次，核对 URL 中的 Item ID、请求头中的 Bearer 认证、状态码 201 和响应体。统计时只计 POST。
2. 在 `setQueryData` 下一行停住，在 Console 求值 `queryClient.getQueryData(["summary-jobs", "last-created", item.id])`。它应等于响应的 `id`。用第 2 课 GET 再查一次，进度应为 0。
3. 对 A、B、A 依次生成，记录 J1、J2、J3。A 的最近任务应为 J3，B 的最近任务仍为 J2。第 1 课的表里三行都在。
4. 慢速网络下快速双击，同一次提交只见一次 POST。请求结束后可以主动再生成。
5. 用 DevTools 的请求阻止功能临时阻止创建 URL，观察错误提示、弹窗和按钮恢复。解除阻止后手动重试。测试权限时留意全局处理器遇到 401 或 403 会清理令牌并跳到登录页。

## 5. 本课最终代码

### frontend/src/components/Items/GenerateSummary.tsx

```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Sparkles } from "lucide-react"
import { useRef, useState } from "react"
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
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils.ts"

interface GenerateSummaryProps {
  item: ItemPublic
  onSuccess: () => void
}

const GenerateSummary = ({ item, onSuccess }: GenerateSummaryProps) => {
  const [isOpen, setIsOpen] = useState(false)
  const submittingRef = useRef(false)
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()

  const createSummaryJob = async (itemId: string) => {
    const response = await ItemsService.createSummaryJob({
      path: {
        item_id: itemId,
      },
      timeout: 60000,
    })

    return response.data
  }

  const mutation = useMutation({
    mutationFn: createSummaryJob,
    retry: false,
    networkMode: "always",
    onSuccess: (job) => {
      queryClient.setQueryData(
        ["summary-jobs", "last-created", job.item_id],
        job.id,
      )
      showSuccessToast("Summary task created")

      setIsOpen(false)

      onSuccess()
    },
    onError: handleError.bind(showErrorToast),
    onSettled: () => {
      submittingRef.current = false
    },
  })

  const handleGenerate = () => {
    if (submittingRef.current) {
      return
    }

    submittingRef.current = true

    mutation.mutate(item.id)
  }

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(open) => {
        if (!mutation.isPending) {
          setIsOpen(open)
        }
      }}
    >
      <DialogTrigger asChild>
        <DropdownMenuItem onSelect={(e) => e.preventDefault()}>
          <Sparkles />
          Generate Summary
        </DropdownMenuItem>
      </DialogTrigger>

      <DialogContent
        className="max-h-[90dvh] grid-rows-[auto_minmax(0,1fr)_auto] sm:max-w-md"
        showCloseButton={!mutation.isPending}
      >
        <DialogHeader>
          <DialogTitle>Generate Summary</DialogTitle>
          <DialogDescription>
            Generate a summary for the following item?
          </DialogDescription>
        </DialogHeader>

        <div className="flex min-h-0 min-w-0 flex-col gap-4 overflow-y-auto py-4 [overflow-wrap:anywhere]">
          <div>
            <p className="text-sm font-medium">Title</p>
            <p>{item.title}</p>
          </div>

          <div>
            <p className="text-sm font-medium">Description</p>
            <p className="text-muted-foreground">
              {item.description || "No description"}
            </p>
          </div>
        </div>

        <DialogFooter>
          <DialogClose asChild>
            <Button variant={"outline"} disabled={mutation.isPending}>
              Cancel
            </Button>
          </DialogClose>

          <LoadingButton loading={mutation.isPending} onClick={handleGenerate}>
            Generate
          </LoadingButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export default GenerateSummary
```

<details>
<summary>展开 SDK 生成结果，核对 DTO 和两个方法的签名</summary>

下面摘录生成文件中与摘要相关的定义，依赖的类型和客户端由生成器统一导入。

**types.gen.ts**

```ts
export type SummaryJobPublic = {
    /**
     * Id
     */
    id: string;
    /**
     * Item Id
     */
    item_id: string;
    /**
     * Status
     */
    status: string;
    /**
     * Progress
     */
    progress: number;
    /**
     * Result
     */
    result?: string | null;
    /**
     * Error
     */
    error?: string | null;
    /**
     * Created At
     */
    created_at?: string | null;
    /**
     * Updated At
     */
    updated_at?: string | null;
};

export type itemsCreateSummaryJobData = {
    body?: never;
    path: {
        /**
         * Item Id
         */
        item_id: string;
    };
    query?: never;
    url: '/api/v1/items/{item_id}/summary-jobs';
};

export type itemsCreateSummaryJobErrors = {
    /**
     * Validation Error
     */
    422: HTTPValidationError;
};

export type itemsCreateSummaryJobError = itemsCreateSummaryJobErrors[keyof itemsCreateSummaryJobErrors];

export type itemsCreateSummaryJobResponses = {
    /**
     * Successful Response
     */
    201: SummaryJobPublic;
};

export type itemsCreateSummaryJobResponse = itemsCreateSummaryJobResponses[keyof itemsCreateSummaryJobResponses];

export type summaryJobsReadSummaryJobData = {
    body?: never;
    path: {
        /**
         * Job Id
         */
        job_id: string;
    };
    query?: never;
    url: '/api/v1/summary-jobs/{job_id}';
};

export type summaryJobsReadSummaryJobErrors = {
    /**
     * Validation Error
     */
    422: HTTPValidationError;
};

export type summaryJobsReadSummaryJobError = summaryJobsReadSummaryJobErrors[keyof summaryJobsReadSummaryJobErrors];

export type summaryJobsReadSummaryJobResponses = {
    /**
     * Successful Response
     */
    200: SummaryJobPublic;
};

export type summaryJobsReadSummaryJobResponse = summaryJobsReadSummaryJobResponses[keyof summaryJobsReadSummaryJobResponses];
```

**sdk.gen.ts** 中的 `ItemsService` 新增了下列方法。

```ts
    public static createSummaryJob<ThrowOnError extends boolean = true>(options: Options<itemsCreateSummaryJobData, ThrowOnError>) {
        return (options.client ?? client).post<itemsCreateSummaryJobResponses, itemsCreateSummaryJobErrors, ThrowOnError>({
            responseType: 'json',
            security: [{ scheme: 'bearer', type: 'http' }],
            url: '/api/v1/items/{item_id}/summary-jobs',
            ...options
        });
    }
```

**sdk.gen.ts** 中生成的详情服务供下一课使用。

```ts
export class SummaryJobsService {
    /**
     * Read Summary Job
     */
    public static jobsReadSummaryJob<ThrowOnError extends boolean = true>(options: Options<summaryJobsReadSummaryJobData, ThrowOnError>) {
        return (options.client ?? client).get<summaryJobsReadSummaryJobResponses, summaryJobsReadSummaryJobErrors, ThrowOnError>({
            responseType: 'json',
            security: [{ scheme: 'bearer', type: 'http' }],
            url: '/api/v1/summary-jobs/{job_id}',
            ...options
        });
    }
}
```

</details>

---

[课程大纲](../../COURSE.md)　·　[上一课 · 第 3 课](03-summary-dialog.md)　·　[下一课 · 第 5 课](05-summary-details.md)
