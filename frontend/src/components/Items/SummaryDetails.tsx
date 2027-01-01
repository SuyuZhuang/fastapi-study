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
