from fastapi import HTTPException
from sqlalchemy import select
from sqlmodel import Session

from ktem.db.engine import engine
from ktem.db.models import Settings
from ktem.index.file import FileIndex

from ..schemas import Preferences

PREFERENCE_KEY = "react.preferences"


def user_preferences(saved: dict) -> Preferences:
    return Preferences.model_validate(saved.get(PREFERENCE_KEY, {}))


def app_settings_for_user(app, user_id: str) -> dict:
    values = app.default_settings.flatten()
    with Session(engine) as session:
        saved = session.execute(
            select(Settings).where(Settings.user == user_id)
        ).scalars().first()
    if saved:
        values.update(
            {
                key: value
                for key, value in (saved.setting or {}).items()
                if key in values
            }
        )
    if saved and PREFERENCE_KEY in (saved.setting or {}):
        prefs = user_preferences(saved.setting)
        index = primary_file_index(app)
        if index:
            prefix = f"index.options.{index.id}."
            for key in ("retrieval_mode", "num_retrieval", "use_reranking", "use_llm_reranking", "reranking_llm", "mmr", "prioritize_table"):
                if prefix + key in values:
                    values[prefix + key] = getattr(prefs, key)
        values.update({"reasoning.lang": prefs.language, "reasoning.use": prefs.reasoning,
                       "reasoning.max_context_length": prefs.max_context_length})
        for mode in ("simple", "complex"):
            prefix = f"reasoning.options.{mode}."
            if prefix + "highlight_citation" in values:
                values[prefix + "highlight_citation"] = prefs.citation
            if prefix + "create_mindmap" in values:
                values[prefix + "create_mindmap"] = prefs.mindmap
            if prefix + "n_last_interactions" in values:
                values[prefix + "n_last_interactions"] = prefs.history_turns
        chat_model_key = f"reasoning.options.{prefs.reasoning}.llm"
        if chat_model_key in values and prefs.chat_model:
            values[chat_model_key] = prefs.chat_model
        for model_key in ("planner_llm", "solver_llm"):
            reasoning_model_key = f"reasoning.options.{prefs.reasoning}.{model_key}"
            if reasoning_model_key in values and prefs.chat_model:
                values[reasoning_model_key] = prefs.chat_model
        if index and prefs.reranking_model:
            values[f"index.options.{index.id}.reranking"] = prefs.reranking_model
    return values


def file_index(app, index_id: int):
    for index in app.index_manager.indices:
        if index.id == index_id and isinstance(index, FileIndex):
            return index
    raise HTTPException(status_code=404, detail="找不到此知识库。")


def primary_file_index(app):
    return next(
        (index for index in app.index_manager.indices if isinstance(index, FileIndex)),
        None,
    )
