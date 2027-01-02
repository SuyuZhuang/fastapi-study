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

      void queryClient.invalidateQueries({
        queryKey: ["summary-jobs", "history", job.item_id],
      })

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
