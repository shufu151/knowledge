from fastapi import APIRouter, Depends, HTTPException
from decouple import config

from ktem.embeddings.manager import embedding_models_manager
from ktem.llms.manager import llms
from ktem.rerankings.manager import reranking_models_manager
from ktem.api.services.common import primary_file_index
from theflow.settings import settings as flowsettings

from ..dependencies import current_user, require_admin
from ..schemas import ModelCreate

router = APIRouter(tags=["meta"])


@router.get("/models")
def get_models(user=Depends(current_user)):
    chat_models = []
    for model_id, model_info in llms.info().items():
        specification = model_info.get("spec", {})
        chat_models.append(
            {
                "id": model_id,
                "name": str(specification.get("model") or model_id),
                "default": bool(model_info.get("default")),
            }
        )
    try:
        default_model = llms.get_default_name()
    except ValueError:
        default_model = None
    from ktem.api.app import get_application
    index = primary_file_index(get_application())
    try:
        default_embedding = embedding_models_manager.get_default_name()
    except ValueError:
        default_embedding = None
    configured_embedding = index.config.get("embedding") if index else None
    if configured_embedding in {None, "", "default"}:
        configured_embedding = default_embedding
    embedding_name = next(
        (
            item["name"]
            for item in _models(embedding_models_manager.info())
            if item["id"] == configured_embedding
        ),
        configured_embedding,
    )
    chat_name = next(
        (item["name"] for item in chat_models if item["id"] == default_model),
        default_model,
    )
    return {
        "chat_models": chat_models,
        "default_chat_model": default_model,
        "default_chat_model_name": chat_name,
        "embedding_models": list(embedding_models_manager.options().keys()),
        "default_embedding_model": configured_embedding,
        "default_embedding_model_name": embedding_name,
        "embedding_model_details": _models(embedding_models_manager.info()),
        "chat_model_details": _models(llms.info()),
        "reranking_models": _models(reranking_models_manager.info()),
        "reasoning_modes": ["simple", "complex", "ReAct", "ReWOO"],
        "answer_languages": [{"id": "zh", "name": "中文"}, {"id": "en", "name": "English"}],
        "features": {
            "model_picker": not getattr(flowsettings, "KH_DEMO_MODE", False)
            and not getattr(flowsettings, "KH_SSO_ENABLED", False),
            "web_search": bool(config("TAVILY_API_KEY", default="").strip()),
        },
    }


def _models(infos):
    return [
        {
            "id": name,
            "name": str(info.get("spec", {}).get("model") or name),
            "default": bool(info.get("default")),
        }
        for name, info in infos.items()
    ]


@router.post("/models", status_code=201)
def add_model(payload: ModelCreate, admin=Depends(require_admin)):
    from ktem.embeddings.manager import embedding_models_manager
    from ktem.llms.manager import llms
    from ktem.rerankings.manager import reranking_models_manager

    if payload.name in {
        *llms.info(),
        *embedding_models_manager.info(),
        *reranking_models_manager.info(),
    }:
        raise HTTPException(409, "该模型名称已经存在。")
    if payload.kind == "chat":
        spec = {
            "__type__": "kotaemon.llms.ChatOpenAI",
            "model": payload.model,
            "api_key": payload.api_key,
            "base_url": payload.base_url or None,
            "temperature": 0,
        }
        manager = llms
    elif payload.kind == "embedding":
        spec = {
            "__type__": "kotaemon.embeddings.OpenAIEmbeddings",
            "model": payload.model,
            "api_key": payload.api_key,
            "base_url": payload.base_url or None,
        }
        manager = embedding_models_manager
    else:
        spec = {
            "__type__": "kotaemon.rerankings.CohereReranking",
            "model_name": payload.model,
            "cohere_api_key": payload.api_key,
            "base_url": payload.base_url or None,
        }
        manager = reranking_models_manager
    try:
        manager.add(payload.name, spec, payload.is_default)
    except Exception as error:
        raise HTTPException(422, f"模型添加失败：{error}") from error
    return {"name": payload.name, "kind": payload.kind, "default": payload.is_default}
