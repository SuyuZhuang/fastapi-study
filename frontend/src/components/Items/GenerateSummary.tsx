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
