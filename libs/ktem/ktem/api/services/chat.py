from copy import deepcopy
from datetime import datetime
import logging
from pathlib import Path
import re

from fastapi import HTTPException
from sqlalchemy import select
from sqlmodel import Session
from tzlocal import get_localzone

from ktem.components import reasonings
from kotaemon.agents.tools.assistant_tools import resolve_utility_query
from ktem.db.engine import engine
from ktem.db.models import Conversation
from ktem.index.file.access import list_accessible_sources
from ktem.index.file import FileIndex
from ktem.llms.manager import llms
from ktem.rerankings.manager import reranking_models_manager
from kotaemon.base import BaseComponent, RetrievedDocument

from .common import app_settings_for_user, primary_file_index
from .document_review import get_review_job

logger = logging.getLogger(__name__)


class TemporaryAttachmentRetriever(BaseComponent):
    name: str
    segments: list[dict]

    @staticmethod
    def _terms(value: str) -> set[str]:
        terms = set(re.findall(r"[a-z0-9_.-]+", value.lower()))
        for group in re.findall(r"[\u3400-\u9fff]+", value):
            for size in range(2, min(8, len(group)) + 1):
                terms.update(group[start:start + size] for start in range(len(group) - size + 1))
        return terms

    def run(self, text: str, *args, **kwargs) -> list[RetrievedDocument]:
        query_terms = self._terms(text)
        candidates = []
        for position, segment in enumerate(self.segments):
            content = str(segment.get("text", "")).strip()
            if not content:
                continue
            terms = self._terms(content)
            score = len(query_terms & terms)
            if re.search(r"\d", content):
                score += 1
            candidates.append((score, position, segment, content))
        candidates.sort(key=lambda item: (-item[0], item[1]))
        documents = []
        for _, _, segment, content in candidates[:12]:
            metadata = {
                "file_name": "本次附件：" + self.name,
                "type": "temporary_attachment",
            }
            page = segment.get("page_index")
            if page is not None:
                metadata["page_label"] = str(page + 1)
            documents.append(
                RetrievedDocument(
                    text=f"【待核对临时文件，不是标准依据】\n{content[:1800]}",
                    metadata=metadata,
                )
            )
        return documents


def _structured_evidence(metadata: dict, question: str) -> dict | None:
    item = metadata.get("retrieval_evidence")
    if not isinstance(item, dict):
        return None
    excerpt = str(item.get("excerpt", ""))
    if not excerpt:
        return None

    terms = re.findall(r"[A-Za-z0-9][A-Za-z0-9_.-]*", question)
    for group in re.findall(r"[\u4e00-\u9fff]+", question):
        for size in range(min(8, len(group)), 1, -1):
            terms.extend(group[start : start + size] for start in range(len(group) - size + 1))
    match_start = item.get("highlight_start")
    match_end = item.get("highlight_end")
    if not isinstance(match_start, int) or not isinstance(match_end, int):
        match_start = match_end = None
    if match_start is None:
        for term in sorted(set(terms), key=len, reverse=True):
            match = re.search(re.escape(term), excerpt, flags=re.IGNORECASE)
            if match:
                match_start, match_end = match.span()
                break

    if len(excerpt) > 640:
        center = (match_start + match_end) // 2 if match_start is not None else 0
        start = max(0, min(center - 280, len(excerpt) - 640))
        excerpt = excerpt[start : start + 640]
        if match_start is not None:
            match_start -= start
            match_end -= start
            if match_start < 0 or match_end > len(excerpt):
                match_start = match_end = None

    return {
        "kind": str(metadata.get("evidence_type") or "citation"),
        "source": str(item.get("source") or "未知来源"),
        "url": item.get("url"),
        "file_id": item.get("file_id"),
        "page": item.get("page"),
        "excerpt": excerpt,
        "highlight_start": match_start,
        "highlight_end": match_end,
        "score": item.get("score"),
    }


def _choose_reasoning(settings: dict, requested: str | None):
    reasoning_id = requested or settings.get("reasoning.use", "simple")
    if reasoning_id not in reasonings:
        raise HTTPException(status_code=422, detail="所选推理模式不可用。")
    return reasoning_id, reasonings[reasoning_id]


def _choose_model(requested: str | None) -> str:
    if requested:
        if requested not in llms.options():
            raise HTTPException(status_code=422, detail="所选聊天模型不可用。")
        return requested
    try:
        return llms.get_default_name()
    except ValueError as error:
        raise HTTPException(status_code=503, detail="尚未配置可用的聊天模型。") from error


def _build_retrievers(application, settings, user, filters):
    retrievers = []
    primary_index = primary_file_index(application)
    for index in application.index_manager.indices:
        if not isinstance(index, FileIndex) or index is not primary_index:
            continue
        accessible = list_accessible_sources(index, user.id)
        accessible_ids = {source.id for source in accessible}
        if filters.scope == "select" and any(
            file_id not in accessible_ids for file_id in filters.file_ids
        ):
            raise HTTPException(
                status_code=403,
                detail="所选文件不存在，或你没有查看权限。",
            )
        selected_ids = (
            list(accessible_ids)
            if filters.scope == "all"
            else filters.file_ids
        )
        selected = {"file_ids": selected_ids}
        retrievers.extend(
            index.get_retriever_pipelines(settings, user.id, selected)
        )
    return retrievers


def _should_search_knowledge(model_id: str, message: str, history: list) -> bool:
    """Ask the selected model whether this turn needs private knowledge retrieval."""
    recent_history = history[-3:]
    history_text = "\\n".join(
        f"User: {str(turn[0])[:500]}\\nAssistant: {str(turn[1])[:500]}"
        for turn in recent_history
        if isinstance(turn, (list, tuple)) and len(turn) >= 2
    )
    prompt = (
        "Decide whether answering the user's message requires searching the user's "
        "private company knowledge base. Reply with SEARCH when the answer depends "
        "on internal company information, product specifications, uploaded documents, "
        "device instructions, or specific facts from the conversation history. Reply "
        "with DIRECT for general knowledge, small talk, or writing requests that do "
        "not need private company material. The local tools already handle current "
        "date, time, basic arithmetic, and unit conversion. Use the history to resolve "
        "follow-up questions. Reply with exactly SEARCH or DIRECT.\\n"
        f"Conversation history:\\n{history_text or 'None'}\\n"
        f"User message: {message}"
    )
    try:
        model = llms.get(model_id)
        response = model(prompt)
        decision = str(
            getattr(response, "content", "") or getattr(response, "text", "")
        ).strip().upper()
        if decision.startswith("DIRECT"):
            return False
        if decision.startswith("SEARCH"):
            return True
    except Exception:
        logger.exception("Knowledge retrieval routing failed; using knowledge retrieval.")
    return True


def stream_chat(application, user, conversation_id: str, payload, filters=None):
    filters = filters or payload
    settings = app_settings_for_user(application, user.id)
    reasoning_id, reasoning_class = _choose_reasoning(settings, payload.reasoning)
    model_id = _choose_model(payload.model)
    answer_language = getattr(filters, "answer_language", None) or payload.language
    if answer_language:
        settings["reasoning.lang"] = answer_language
    model_key = f"reasoning.options.{reasoning_id}.llm"
    if model_key in settings:
        settings[model_key] = model_id
    citation = filters.citation or payload.citation or settings.get(f"reasoning.options.{reasoning_id}.highlight_citation")
    if citation:
        settings[f"reasoning.options.{reasoning_id}.highlight_citation"] = citation
    mindmap = filters.mindmap if filters.mindmap is not None else payload.mindmap
    if mindmap is not None:
        settings[f"reasoning.options.{reasoning_id}.create_mindmap"] = mindmap
    if reasoning_id == "ReWOO":
        settings[f"reasoning.options.{reasoning_id}.planner_llm"] = model_id
        settings[f"reasoning.options.{reasoning_id}.solver_llm"] = model_id

    with Session(engine) as session:
        conversation = session.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user == user.id,
            )
        ).scalars().one_or_none()
        if conversation is None:
            raise HTTPException(status_code=404, detail="找不到此对话。")
        conversation_data = deepcopy(conversation.data_source or {})
        history = conversation_data.get("messages", [])
        saved_state = conversation_data.get("state", {"app": {"regen": False}})

    index = primary_file_index(application)
    if index:
        prefix = f"index.options.{index.id}."
        for key in ("retrieval_mode", "num_retrieval", "use_reranking", "use_llm_reranking", "reranking_llm", "mmr", "prioritize_table"):
            value = getattr(filters, key, None)
            if value is not None and prefix + key in settings:
                settings[prefix + key] = value
    reranking_model = filters.reranking_model or payload.reranking_model
    if reranking_model:
        if reranking_model not in reranking_models_manager.options():
            raise HTTPException(status_code=422, detail="所选重排模型不可用。")
        if index:
            settings[f"index.options.{index.id}.reranking"] = reranking_model

    temporary_job = None
    if payload.review_id:
        temporary_job = get_review_job(payload.review_id, user.id)
        if temporary_job is None:
            raise HTTPException(status_code=404, detail="临时附件不存在，或已超过保留时间。")
        if not temporary_job.get("segments"):
            raise HTTPException(status_code=409, detail="临时附件仍在解析，请稍后再发送问题。")
    retrieval_filters = filters
    if temporary_job and temporary_job.get("knowledge_file_ids"):
        retrieval_filters = filters.model_copy(
            update={
                "scope": "select",
                "file_ids": temporary_job["knowledge_file_ids"],
            }
        )

    utility_answer = None if temporary_job else resolve_utility_query(payload.message)
    if utility_answer is not None:
        retrievers = []
    elif reasoning_id in {"ReAct", "ReWOO"}:
        # These agents inspect their registered tools and decide whether to call
        # SearchDoc for this turn.
        retrievers = _build_retrievers(application, settings, user, retrieval_filters)
    elif temporary_job or _should_search_knowledge(model_id, payload.message, history):
        retrievers = _build_retrievers(application, settings, user, retrieval_filters)
    else:
        retrievers = []
    if temporary_job:
        retrievers.append(
            TemporaryAttachmentRetriever(
                name=temporary_job["name"],
                segments=temporary_job["segments"],
            )
        )
    if temporary_job:
        message_attachments = deepcopy(conversation_data.get("message_attachments", {}))
        message_attachments[str(len(history))] = {
            "name": temporary_job["name"],
            "review_id": temporary_job["id"],
            "is_image": Path(temporary_job["source_path"]).suffix.lower()
            in {".png", ".jpg", ".jpeg", ".webp"},
        }
    else:
        message_attachments = conversation_data.get("message_attachments", {})
    if reasoning_id in {"ReAct", "ReWOO"}:
        tool_key = f"reasoning.options.{reasoning_id}.tools"
        enabled_tools = list(settings.get(tool_key, []))
        for tool_name in ("CurrentTime", "Calculator", "SpecificationLookup"):
            if tool_name not in enabled_tools:
                enabled_tools.append(tool_name)
        settings[tool_key] = enabled_tools
    pipeline_state = {
        "app": deepcopy(saved_state.get("app", {"regen": False})),
        "pipeline": deepcopy(saved_state.get(reasoning_id, {})),
        "user_id": user.id,
        "conversation_id": conversation_id,
    }
    pipeline = (
        reasoning_class.get_pipeline(settings, pipeline_state, retrievers)
        if utility_answer is None
        else None
    )
    answer_parts = []
    cited_evidence = []
    retrieved_evidence = []
    try:
        if utility_answer is not None:
            answer_parts.append(utility_answer)
            yield {"event": "token", "data": utility_answer}
        else:
            for response in pipeline.stream(payload.message, conversation_id, history):
                if response is None or response.channel is None:
                    continue
                if response.channel == "chat" and response.content:
                    token = str(response.content)
                    answer_parts.append(token)
                    yield {"event": "token", "data": token}
                elif response.channel == "info" and response.content and citation != "off":
                    evidence_item = _structured_evidence(
                        getattr(response, "metadata", {}) or {}, payload.message
                    )
                    if evidence_item:
                        target = (
                            retrieved_evidence
                            if evidence_item["kind"] == "retrieved"
                            else cited_evidence
                        )
                        if evidence_item not in target:
                            target.append(evidence_item)
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"模型推理失败：{error}") from error

    answer = "".join(answer_parts) or "未能根据当前资料生成回答。"
    if not answer_parts:
        yield {"event": "token", "data": answer}
    messages = list(history) + [[payload.message, answer]]
    state = deepcopy(saved_state)
    state[reasoning_id] = pipeline_state.get("pipeline", {})
    state.setdefault("app", {})["regen"] = False
    selected_file_ids = list_accessible_sources(primary_file_index(application), user.id) if filters.scope == "all" and primary_file_index(application) else []
    selected_file_ids = [source.id for source in selected_file_ids] if filters.scope == "all" else filters.file_ids
    selected = dict(conversation_data.get("selected", {}))
    primary_index = primary_file_index(application)
    if primary_index:
        selected[str(primary_index.id)] = (
            ["select", selected_file_ids, user.id]
            if selected_file_ids
            else ["all", [], user.id]
        )
    evidence = cited_evidence or retrieved_evidence[:3]
    retrieval_messages = list(conversation_data.get("retrieval_messages", []))
    retrieval_messages.append(evidence)

    with Session(engine) as session:
        conversation = session.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user == user.id,
            )
        ).scalars().one()
        if conversation.name.startswith("Untitled"):
            conversation.name = payload.message[:60]
        conversation_data.update(
            messages=messages,
            message_attachments=message_attachments,
            selected=selected,
            retrieval_messages=retrieval_messages,
            plot_history=list(conversation_data.get("plot_history", [])) + [None],
            state=state,
        )
        conversation.data_source = conversation_data
        conversation.date_updated = datetime.now(get_localzone())
        session.add(conversation)
        session.commit()
    if evidence:
        yield {"event": "evidence", "data": evidence}
    yield {
        "event": "done",
        "data": {"conversation_id": conversation_id, "message": answer},
    }
