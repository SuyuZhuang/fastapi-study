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
          onOpenJob={setJobId}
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
