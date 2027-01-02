import { useMutation, useQueryClient } from "@tanstack/react-query"
import { isAxiosError } from "axios"

import { type SummaryJobPublic, SummaryJobsService } from "@/client"
import { Button } from "@/components/ui/button"

interface JobActionsProps {
  job: SummaryJobPublic
  onCancelled: (saved: SummaryJobPublic) => void
  onOpenJob: (id: string) => void
  onRefresh: () => void
}

export default function JobActions({
  job,
  onCancelled,
  onOpenJob,
  onRefresh,
}: JobActionsProps) {
  const queryClient = useQueryClient()
  const action = useMutation({
    retry: false,
    networkMode: "always",
    mutationFn: async (operation: "cancel" | "retry") => {
      const options = { path: { job_id: job.id }, timeout: 60000 }
      const response =
        operation === "cancel"
          ? await SummaryJobsService.jobsCancelSummaryJob(options)
          : await SummaryJobsService.jobsRetrySummaryJob(options)
      return response.data
    },
    onSuccess: (saved, operation) => {
      if (operation === "cancel") onCancelled(saved)
      void queryClient.invalidateQueries({
        queryKey: ["summary-jobs", "history", saved.item_id],
      })
    },
  })

  if (action.isSuccess && action.variables === "retry") {
    const childId = action.data.id
    return <Button onClick={() => onOpenJob(childId)}>Open retry</Button>
  }

  const canCancel = job.status === "pending" || job.status === "running"
  if (!canCancel && job.status !== "failed") return null

  if (action.isError) {
    const conflict =
      isAxiosError(action.error) && action.error.response?.status === 409
    return (
      <div className="grid gap-2">
        <p role="alert">
          {conflict ? "Job status changed." : "Could not confirm the request."}
        </p>
        <Button variant="outline" onClick={onRefresh}>
          Refresh status
        </Button>
      </div>
    )
  }

  return (
    <Button
      variant="outline"
      disabled={action.isPending || action.isSuccess}
      onClick={() => action.mutate(canCancel ? "cancel" : "retry")}
    >
      {canCancel ? "Cancel job" : "Retry job"}
    </Button>
  )
}
