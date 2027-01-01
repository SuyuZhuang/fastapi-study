# 第 3 课 · 从表格行打开「生成摘要」弹窗

[课程大纲](../../COURSE.md) · 前端 · 代码基准 `0b498c1`

本课先把一个交互做对。点击 A 行的 **Generate Summary**，弹窗显示 A 的标题和描述。点 **Generate** 后控制台打印 A 的 ID，弹窗和菜单依次关闭。切到 B 行，打印的 ID 随之变化。第 4 课再用这个 ID 发请求。

## 1. 跟踪当前行数据

启动后端后，在另一个 PowerShell 窗口从项目根目录启动前端。首次使用时按 [开发说明](../../development.md) 安装依赖。登录 [Items 页面](http://localhost:5173/items)，创建两条标题不同的笔记，给其中一条留空描述。

```powershell
Set-Location frontend
npm run dev
```

按下面的顺序用 IDE 的「跳转到定义」追踪一遍。

| 文件 | 观察点 |
| --- | --- |
| [items.tsx](../../frontend/src/routes/_layout/items.tsx) | `ItemsService.readItems` 的 Axios 响应取一次 `.data` 得到分页对象，`items.data` 才是行数组 |
| [columns.tsx](../../frontend/src/components/Items/columns.tsx) | `actions` 列用 `row.original` 取得当前行完整的 `ItemPublic` |
| [ItemActionsMenu.tsx](../../frontend/src/components/Items/ItemActionsMenu.tsx) | 父组件接收 `item`，控制下拉菜单的 `open` |
| [DeleteItem.tsx](../../frontend/src/components/Items/DeleteItem.tsx) | 参考菜单项如何触发 Dialog，以及成功后如何通知父组件 |

```tsx
<ItemActionsMenu item={row.original} />
```

对照 Java，`ItemPublic` 像一个输入 DTO，`onSuccess: () => void` 像调用方传进来的 `Runnable`。TSX 中 `item={item}` 左边是子组件的参数名，右边是当前作用域里的变量。`onSuccess={() => setOpen(false)}` 传递一个函数，子组件稍后调用它。

## 2. 分三次跑通交互

1. 在 `frontend/src/components/Items` 新建 `GenerateSummary.tsx`。声明 Props，先返回能显示 `item.title` 的弹窗。在菜单的 Edit 和 Delete 之间挂载组件，检查两行能否显示各自的标题。
2. 加上 `useState(false)` 和 `onOpenChange`。让 `DialogTrigger asChild` 把触发行为交给菜单项。菜单默认选中后会关闭，子树也会随之卸载。`onSelect` 调用 `preventDefault()` 后，弹窗才能继续留在页面上。
3. 加上描述、取消和确认。取消通过 `DialogClose` 关闭弹窗。确认调用 `handleGenerate`，先打印当前行，再关闭弹窗并回调父组件。写 `onClick={handleGenerate}`，在点击时调用。若写成 `handleGenerate()` 就会在渲染过程中执行。

| 操作 | 父菜单 `open` | 子弹窗 `isOpen` |
| --- | --- | --- |
| 展开行菜单 | true | false |
| 选中 Generate Summary | true | true |
| 点 Cancel 或按一次 Esc | true | false |
| 再打开并确认 | false | 关闭，组件随菜单卸载 |

## 3. 让长内容在小屏上可读

[DialogContent](../../frontend/src/components/ui/dialog.tsx) 已使用 Grid 布局。给它三行，头尾根据内容取高，中间使用 `minmax(0,1fr)`。`max-h-[90dvh]` 限制总高度，`min-h-0 overflow-y-auto` 让正文缩小并在内部滚动。`min-w-0` 和 `[overflow-wrap:anywhere]` 让连续英文或长链接也能折行。

## 4. 断点与验收

- [ ] 在 Chrome DevTools 的 Sources 中打开 `GenerateSummary.tsx`，在 `handleGenerate` 第一行停住。分别确认 A 和 B，比较 `item.id` 与表格里的 ID。
- [ ] 在 `onSuccess` 对应的 `setOpen(false)` 处停住。取消时跳过此断点，确认时命中。按 Esc 后可继续用键盘操作菜单。
- [ ] 空描述显示 `No description`。用 200 个连续英文字母测试长标题，在 375 像素宽的设备视图下检查正文滚动和底部按钮。
- [ ] Network 清空记录后筛选 `summary-jobs`。整个练习期间创建请求数为 **0**。开发模式下组件函数可能多次执行，以确认回调和 Network 记录判断实际操作次数。

## 5. 本课最终代码

以下是第 3 课结束时的完整组件，适合回看接入 HTTP 之前的事件流程。当前仓库中的同名组件已在 [第 4 课](04-create-mutation.md) 继续演进。

### frontend/src/components/Items/GenerateSummary.tsx

```tsx
import { Sparkles } from "lucide-react"
import { useState } from "react"

import type { ItemPublic } from "@/client"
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

interface GenerateSummaryProps {
  item: ItemPublic
  onSuccess: () => void
}

const GenerateSummary = ({ item, onSuccess }: GenerateSummaryProps) => {
  const [isOpen, setIsOpen] = useState(false)

  const handleGenerate = () => {
    console.log("Item ID:", item.id)
    console.log("Item Title:", item.title)

    setIsOpen(false)
    onSuccess()
  }

  return (
    <Dialog open={isOpen} onOpenChange={setIsOpen}>
      <DialogTrigger asChild>
        <DropdownMenuItem onSelect={(e) => e.preventDefault()}>
          <Sparkles />
          Generate Summary
        </DropdownMenuItem>
      </DialogTrigger>

      <DialogContent className="max-h-[90dvh] grid-rows-[auto_minmax(0,1fr)_auto] sm:max-w-md">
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
            <Button variant={"outline"}>Cancel</Button>
          </DialogClose>

          <Button onClick={handleGenerate}>Generate</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export default GenerateSummary
```

### frontend/src/components/Items/ItemActionsMenu.tsx

```tsx
import { EllipsisVertical } from "lucide-react"
import { useState } from "react"

import type { ItemPublic } from "@/client"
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
        <DeleteItem id={item.id} onSuccess={() => setOpen(false)} />
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
```

---

[课程大纲](../../COURSE.md)　·　[上一课 · 第 2 课](02-read-summary-job.md)　·　[下一课 · 第 4 课](04-create-mutation.md)
