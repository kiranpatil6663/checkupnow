from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Literal
from app.services.llm_service import parse_patient_intent, handle_chat_with_tools
from app.core.logging_config import logger

router = APIRouter(prefix="/api/ai", tags=["intent"])


class IntentRequest(BaseModel):
    message: str


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    text: str


class ChatRequest(BaseModel):
    message: str
    token: str | None = None
    history: list[HistoryMessage] = []   # last few messages, oldest first, NOT including the current message


@router.post("/parse-intent")
async def parse_intent(request: IntentRequest):
    if not request.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    try:
        result = await parse_patient_intent(request.message)
        return {"success": True, "data": result}
    except ValueError as e:
        logger.error(f"Intent parsing endpoint error: {str(e)}")
        raise HTTPException(status_code=400, detail="Could not understand the request. Please rephrase.")


@router.post("/chat")
async def chat(request: ChatRequest):
    if not request.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    try:
        reply = await handle_chat_with_tools(
            request.message,
            user_token=request.token,
            history=[h.model_dump() for h in request.history],
        )
        return {"success": True, "reply": reply}
    except ValueError as e:
        logger.error(f"Chat endpoint error: {str(e)}")
        raise HTTPException(status_code=422, detail=str(e))