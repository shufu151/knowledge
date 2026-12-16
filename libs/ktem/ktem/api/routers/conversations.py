from datetime import datetime

import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlmodel import Session
from tzlocal import get_localzone

from ktem.db.engine import engine
from ktem.db.models import Conversation

from ..dependencies import current_user
from ..schemas import AdvancedChatRequest, ChatRequest, ConversationRename

router = APIRouter(prefix="/conversations", tags=["conversations"])


def _owned_conversation(session: Session, conversation_id: str, user_id: str):
    conversation = session.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user == user_id,
        )
    ).scalars().one_or_none()
    if conversation is None:
        raise HTTPException(status_code=404, detail="找不到此对话。")
    return conversation


def _conversation_payload(conversation: Conversation) -> dict:
    data = conversation.data_source or {}
    return {
        "id": conversation.id,
        "name": conversation.name,
        "created_at": conversation.date_created.isoformat(),
        "updated_at": conversation.date_updated.isoformat(),
        "messages": data.get("messages", []),
        "message_attachments": data.get("message_attachments", {}),
        "selected": data.get("selected", {}),
        "retrieval_messages": data.get("retrieval_messages", []),
        "plot_history": data.get("plot_history", []),
    }


@router.get("")
def list_conversations(user=Depends(current_user)):
    with Session(engine) as session:
        conversations = session.execute(
            select(Conversation)
            .where(Conversation.user == user.id)
            .order_by(Conversation.date_updated.desc())
        ).scalars().all()
        return [_conversation_payload(item) for item in conversations]


@router.post("", status_code=201)
def create_conversation(user=Depends(current_user)):
    with Session(engine) as session:
        conversation = Conversation(user=user.id)
        session.add(conversation)
        session.commit()
        session.refresh(conversation)
        return _conversation_payload(conversation)


@router.get("/{conversation_id}")
def get_conversation(conversation_id: str, user=Depends(current_user)):
    with Session(engine) as session:
        return _conversation_payload(_owned_conversation(session, conversation_id, user.id))


@router.post("/{conversation_id}/chat")
def chat(conversation_id: str, payload: ChatRequest, user=Depends(current_user)):
    from ktem.api.app import get_application
    from ktem.api.services.chat import stream_chat

    return _stream_response(stream_chat(get_application(), user, conversation_id, payload))


@router.post("/{conversation_id}/chat/advanced")
def advanced_chat(
    conversation_id: str,
    payload: AdvancedChatRequest,
    user=Depends(current_user),
):
    from ktem.api.app import get_application
    from ktem.api.services.chat import stream_chat

    return _stream_response(
        stream_chat(get_application(), user, conversation_id, payload, payload.filters)
    )


def _stream_response(events):
    def body():
        try:
            for event in events:
                data = json.dumps(event["data"], ensure_ascii=False)
                yield f"event: {event['event']}\ndata: {data}\n\n"
        except Exception as error:
            data = json.dumps(str(error), ensure_ascii=False)
            yield f"event: error\ndata: {data}\n\n"

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.patch("/{conversation_id}")
def rename_conversation(
    conversation_id: str,
    payload: ConversationRename,
    user=Depends(current_user),
):
    with Session(engine) as session:
        conversation = _owned_conversation(session, conversation_id, user.id)
        conversation.name = payload.name.strip()
        conversation.date_updated = datetime.now(get_localzone())
        session.add(conversation)
        session.commit()
        session.refresh(conversation)
        return _conversation_payload(conversation)


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: str, user=Depends(current_user)):
    with Session(engine) as session:
        conversation = _owned_conversation(session, conversation_id, user.id)
        session.delete(conversation)
        session.commit()
