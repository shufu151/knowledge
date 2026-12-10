from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from ktem.db.engine import engine
from ktem.db.models import Settings
from ktem.llms.manager import llms
from ktem.embeddings.manager import embedding_models_manager
from ktem.rerankings.manager import reranking_models_manager

from ..dependencies import current_user
from ..schemas import Preferences
from ..services.common import PREFERENCE_KEY, user_preferences

router = APIRouter(prefix="/preferences", tags=["preferences"])


@router.get("")
def read_preferences(user=Depends(current_user)):
    with Session(engine) as session:
        row = session.exec(select(Settings).where(Settings.user == user.id)).first()
        prefs = user_preferences(row.setting or {} if row else {})
    if not prefs.chat_model:
        try:
            prefs.chat_model = llms.get_default_name()
        except ValueError:
            pass
    if not prefs.embedding_model:
        try:
            prefs.embedding_model = embedding_models_manager.get_default_name()
        except ValueError:
            pass
    if not prefs.reranking_model:
        try:
            prefs.reranking_model = reranking_models_manager.get_default_name()
        except ValueError:
            pass
    return prefs


@router.put("")
def save_preferences(payload: Preferences, user=Depends(current_user)):
    if payload.reranking_llm and payload.reranking_llm not in llms.options():
        raise HTTPException(422, "所选相关性评分模型不可用。")
    if payload.chat_model and payload.chat_model not in llms.options():
        raise HTTPException(422, "聊天模型不存在。")
    if payload.embedding_model and payload.embedding_model not in embedding_models_manager.options():
        raise HTTPException(422, "Embedding 模型不存在。")
    if payload.reranking_model and payload.reranking_model not in reranking_models_manager.options():
        raise HTTPException(422, "重排模型不存在。")
    with Session(engine) as session:
        row = session.exec(select(Settings).where(Settings.user == user.id)).first()
        if row is None:
            row = Settings(user=user.id)
        row.setting = {**(row.setting or {}), PREFERENCE_KEY: payload.model_dump()}
        session.add(row)
        session.commit()
    return payload
