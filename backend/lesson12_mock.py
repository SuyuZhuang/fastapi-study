import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

app = FastAPI()


class Message(BaseModel):
    content: str


class ChatRequest(BaseModel):
    messages: list[Message] = Field(min_length=1)


def frame(content: str, reason: str | None = None) -> str:
    choice = {"delta": {"content": content}, "finish_reason": reason}
    return "data: " + json.dumps({"choices": [choice]}, ensure_ascii=False) + "\n\n"


@app.post("/chat/completions")
async def chat(payload: ChatRequest) -> StreamingResponse:
    note = payload.messages[-1].content

    async def generate() -> AsyncIterator[str]:
        if "[slow]" in note:
            await asyncio.sleep(5)
        yield frame("2027年1月15日上线，")
        await asyncio.sleep(1.5)
        if "[cut]" in note:
            return
        yield frame("预算上限为3万元，")
        await asyncio.sleep(1.5)
        yield frame("上线后须在10个工作日内完成验收。", "stop")
        yield "data: [DONE]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")
