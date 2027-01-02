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

import JobActions from "./JobActions"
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
      {job.retry_of_id && <p>Retry of {job.retry_of_id}</p>}
      {job.status === "cancelled" && <p>Summary cancelled.</p>}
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
  onOpenJob: (id: string) => void
  onRetry: () => void
}

export function LiveJob({ jobId, onOpenJob, onRetry }: LiveJobProps) {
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

          // The cancel response can arrive before older progress events.
          setJob((current) =>
            current?.status === "cancelled" ? current : next,
          )
          setNotice("")
          after = seq
          retries = 0
          if (["success", "failed", "cancelled"].includes(next.status)) {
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
      {!job && !notice && <p role="status">Connecting…</p>}
      {notice && <p role={failed ? "alert" : "status"}>{notice}</p>}
      {failed && (
        <Button variant="outline" onClick={onRetry}>
          Reconnect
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
                onOpenJob={setJobId}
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
