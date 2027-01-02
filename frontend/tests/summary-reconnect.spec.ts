import { expect, test } from "@playwright/test"

test("摘要事件流中断后从最后收到的序号继续", async ({ page }) => {
  const item = { id: "item-14", title: "Lesson 14", owner_id: "alice" }
  const job = { id: "job-14", item_id: item.id, status: "running", progress: 50 }
  const done = { ...job, status: "success", progress: 100, result: "恢复成功" }
  const jobPath = `/api/v1/summary-jobs/${job.id}`
  const cursors: string[] = []

  await page.addInitScript(() => localStorage.setItem("access_token", "test"))
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url())
    switch (url.pathname) {
      case "/api/v1/users/me":
        return route.fulfill({
          json: { id: "alice", email: "alice@example.com", is_superuser: false },
        })
      case "/api/v1/items/":
        return route.fulfill({ json: { data: [item], count: 1 } })
      case `/api/v1/items/${item.id}/summary-jobs`:
        return route.fulfill({ json: { data: [job], count: 1 } })
      case jobPath:
        return route.fulfill({ json: done })
      case `${jobPath}/events`: {
        const after = url.searchParams.get("after")
        if (after !== "0" && after !== "1") return route.abort()
        cursors.push(after)
        const snapshot = after === "0" ? job : done
        const seq = after === "0" ? 1 : 2
        // End the first response before the job reaches a terminal state.
        return route.fulfill({
          contentType: "text/event-stream",
          body: `id: ${seq}\nevent: ${snapshot.status}\ndata: ${JSON.stringify(snapshot)}\n\n`,
        })
      }
      default:
        return route.abort()
    }
  })

  await page.goto("/items")
  const row = page.getByRole("row").filter({ hasText: item.title })
  await row.getByRole("button").last().click()
  await page.getByRole("menuitem", { name: "Summary History" }).click()
  await page.getByRole("button", { name: /job-14/ }).click()

  const dialog = page.getByRole("dialog")
  await expect(dialog.getByText("Reconnecting…")).toBeVisible()
  await expect(dialog.getByText("恢复成功")).toBeVisible()
  await expect(dialog.getByRole("progressbar")).toHaveAttribute("value", "100")
  expect(cursors).toContain("0")
  expect(cursors[cursors.length - 1]).toBe("1")
})
