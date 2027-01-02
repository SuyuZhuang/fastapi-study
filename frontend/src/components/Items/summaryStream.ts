import { z } from "zod"

const snapshot = z.object({
  id: z.string(),
  item_id: z.string(),
  retry_of_id: z.string().nullish(),
  status: z.enum(["pending", "running", "success", "failed", "cancelled"]),
  progress: z.number().int().min(0).max(100),
  result: z.string().nullish(),
  error: z.string().nullish(),
  created_at: z.string().nullish(),
  updated_at: z.string().nullish(),
})

export class StreamError extends Error {
  constructor(
    message: string,
    readonly status?: number,
  ) {
    super(message)
  }
}

function parseFrame(lines: string[], jobId: string) {
  let id = ""
  let event = ""
  const data: string[] = []

  for (const line of lines) {
    if (line.startsWith(":")) continue
    const split = line.indexOf(":")
    if (split < 0) continue
    const field = line.slice(0, split)
    const value = line.slice(split + 1).replace(/^ /, "")
    if (field === "id") id = value
    if (field === "event") event = value
    if (field === "data") data.push(value)
  }

  if (!data.length) return
  const seq = Number(id)
  if (!Number.isSafeInteger(seq) || seq < 1) {
    throw new StreamError("Invalid event ID")
  }
  const job = snapshot.parse(JSON.parse(data.join("\n")))
  if (job.id !== jobId || job.status !== event) {
    throw new StreamError("Unexpected job or status")
  }
  return { seq, job }
}

export async function* readFrames(
  body: ReadableStream<Uint8Array>,
  jobId: string,
) {
  const reader = body.getReader()
  const decoder = new TextDecoder("utf-8", { fatal: true })
  let buffer = ""
  let lines: string[] = []

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) return

      buffer += decoder.decode(value, { stream: true })
      const parts = buffer.split(/\r?\n/)
      buffer = parts.pop() ?? ""

      for (const line of parts) {
        if (line !== "") {
          lines.push(line)
          continue
        }
        const frame = parseFrame(lines, jobId)
        lines = []
        if (frame) yield frame
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}

export async function* subscribe(
  jobId: string,
  after: number,
  signal: AbortSignal,
) {
  const token = localStorage.getItem("access_token")
  if (!token) throw new StreamError("Please sign in", 401)

  const base = import.meta.env.VITE_API_URL ?? ""
  const path = `/api/v1/summary-jobs/${jobId}/events?after=${after}`
  const response = await fetch(base + path, {
    headers: {
      Accept: "text/event-stream",
      Authorization: `Bearer ${token}`,
    },
    signal,
  })

  if (!response.ok) {
    throw new StreamError(`HTTP ${response.status}`, response.status)
  }
  const type = response.headers.get("content-type") ?? ""
  if (!response.body || !type.startsWith("text/event-stream")) {
    throw new StreamError("Expected an event stream")
  }
  yield* readFrames(response.body, jobId)
}
