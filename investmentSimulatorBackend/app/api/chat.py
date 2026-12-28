import os
from typing import Literal

from fastapi import APIRouter, HTTPException
from groq import Groq
from pydantic import BaseModel, Field, ValidationError

from app.chat.handlers import ChatExecution, dispatch_chat_tool
from app.tools import (
    OUT_OF_SCOPE_REPLY,
    extract_tool_call,
    parse_tool_call,
    request_tool_call,
)

router = APIRouter()


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)


@router.post("/api/chat")
def chat(request: ChatRequest) -> dict[str, object]:
    history = [message.model_dump() for message in request.messages]
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Configure a variável de ambiente GROQ_API_KEY para usar o chat.",
        )

    client = Groq(api_key=api_key)
    routing = request_tool_call(client, history)

    try:
        tool_call, _ = extract_tool_call(routing)
    except ValueError as error:
        raise HTTPException(
            status_code=502,
            detail="A IA solicitou mais de uma ferramenta para a mesma mensagem.",
        ) from error

    if tool_call is None:
        return {"status": "answered", "reply": OUT_OF_SCOPE_REPLY}

    try:
        tool_name, intent_data = parse_tool_call(tool_call)
    except (ValidationError, ValueError) as error:
        raise HTTPException(
            status_code=502,
            detail="A IA retornou argumentos inválidos para a ferramenta.",
        ) from error

    return dispatch_chat_tool(
        ChatExecution(
            client=client,
            history=history,
            tool_call=tool_call,
            tool_name=tool_name,
            intent_data=intent_data,
        )
    )
