"""Chat endpoints (synchronous and Server-Sent Events streaming)."""
from __future__ import annotations

import json
from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.graph import get_runner
from app.database import get_db
from app.models import Conversation, Message
from app.schemas import ChatRequest, ChatResponse, ConversationOut, ConversationSummary, MessageOut
from app.services.audit import audit
from app.services.chat_service import ConversationNotFound, run_turn, run_turn_events

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("", response_model=ChatResponse, summary="Send a message and wait for the full agent response")
def chat(req: ChatRequest) -> ChatResponse:
    try:
        result = run_turn(req.message, req.conversation_id)
    except ConversationNotFound:
        raise HTTPException(404, f"Conversation {req.conversation_id} not found")
    am = result["assistant_message"]
    return ChatResponse(conversation_id=result["conversation"]["conversation_id"], user_message=result["user_message"],
                        assistant_message=am, incident_id=am["meta"].get("incident_id"),
                        investigation_id=am["meta"].get("investigation_id"))


@router.post("/stream", summary="Send a message; stream investigation progress as Server-Sent Events",
             description="Events: `conversation`, `user_message`, `progress` (one per completed graph node), "
                         "`assistant_message`, `error`.")
def chat_stream(req: ChatRequest) -> StreamingResponse:
    if req.conversation_id:
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            if db.get(Conversation, req.conversation_id) is None:
                raise HTTPException(404, f"Conversation {req.conversation_id} not found")
        finally:
            db.close()

    def gen() -> Iterator[str]:
        try:
            for ev in run_turn_events(req.message, req.conversation_id):
                yield f"event: {ev['event']}\ndata: {json.dumps(ev['data'], default=str)}\n\n"
        except Exception as exc:  # noqa: BLE001
            yield f"event: error\ndata: {json.dumps({'detail': f'{type(exc).__name__}: {exc}'})}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/history", response_model=list[ConversationSummary], summary="List conversations, newest first")
def history(limit: int = 50, db: Session = Depends(get_db)):
    counts = dict(db.execute(select(Message.conversation_id, func.count()).group_by(Message.conversation_id)).all())
    rows = db.execute(select(Conversation).order_by(Conversation.updated_at.desc()).limit(min(limit, 200))).scalars().all()
    return [ConversationSummary(id=c.id, title=c.title, incident_id=c.incident_id, created_at=c.created_at,
                                updated_at=c.updated_at, message_count=counts.get(c.id, 0)) for c in rows]


@router.get("/{conversation_id}", response_model=ConversationOut, summary="Get a conversation with its messages")
def get_conversation(conversation_id: str, db: Session = Depends(get_db)):
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(404, f"Conversation {conversation_id} not found")
    return ConversationOut(id=conv.id, title=conv.title, incident_id=conv.incident_id, created_at=conv.created_at,
                           updated_at=conv.updated_at, message_count=len(conv.messages),
                           messages=[MessageOut.model_validate(m) for m in conv.messages])


@router.post("/{conversation_id}/clear", response_model=ConversationOut,
             summary="Clear messages and agent memory of a conversation (incidents are kept)")
def clear_conversation(conversation_id: str, db: Session = Depends(get_db)):
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(404, f"Conversation {conversation_id} not found")
    for m in list(conv.messages):
        db.delete(m)
    conv.title = "New conversation"
    conv.incident_id = None
    audit(db, "user", "conversation.clear", "conversation", conversation_id)
    db.commit()
    get_runner().reset_thread(conversation_id)
    return ConversationOut(id=conv.id, title=conv.title, incident_id=None, created_at=conv.created_at,
                           updated_at=conv.updated_at, message_count=0, messages=[])


@router.delete("/{conversation_id}", status_code=204, summary="Delete a conversation (incidents are kept)")
def delete_conversation(conversation_id: str, db: Session = Depends(get_db)):
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(404, f"Conversation {conversation_id} not found")
    db.delete(conv)
    audit(db, "user", "conversation.delete", "conversation", conversation_id)
    db.commit()
    get_runner().reset_thread(conversation_id)
