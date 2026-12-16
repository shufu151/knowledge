from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlmodel import Session

from ktem.db.engine import engine as metadata_engine
from ktem.index.file.access import list_accessible_sources
from ..dependencies import current_user
from ..schemas import RetrievalEvaluationRequest, RetrievalFilters
from ..services.common import app_settings_for_user, primary_file_index
from ..services.retrieval_evaluation import evaluate_case

router = APIRouter(prefix="/evaluation", tags=["evaluation"])


def _application():
    from ktem.api.app import get_application

    return get_application()


def _file_id(document):
    metadata = document.metadata or {}
    return metadata.get("file_id") or metadata.get("source_id")


@router.post("/retrieval")
def evaluate_retrieval(payload: RetrievalEvaluationRequest, user=Depends(current_user)):
    application = _application()
    index = primary_file_index(application)
    if index is None:
        raise HTTPException(503, "当前没有可评测的知识库。")
    accessible = list_accessible_sources(index, user.id)
    accessible_by_id = {source.id: source for source in accessible}
    accessible_ids = set(accessible_by_id)
    expected = {
        file_id
        for case in payload.cases
        for file_id in case.expected_file_ids
    }
    if not expected.issubset(accessible_ids):
        raise HTTPException(403, "样本中包含当前账号无权访问的文件。")

    settings = app_settings_for_user(application, user.id)
    settings[f"index.options.{index.id}.num_retrieval"] = payload.top_k
    from ..services.chat import _build_retrievers

    results = []
    for case in payload.cases:
        retrievers = _build_retrievers(
            application, settings, user, RetrievalFilters(scope="all"),
        )
        documents = []
        for retriever in retrievers:
            documents.extend(retriever(text=case.query))
        chunk_ids = {document.doc_id for document in documents if document.doc_id}
        Index = index._resources["Index"]
        with Session(metadata_engine) as session:
            source_by_chunk = dict(session.execute(
                select(Index.target_id, Index.source_id).where(
                    Index.target_id.in_(chunk_ids),
                    Index.relation_type == "document",
                )
            ).all()) if chunk_ids else {}
        ranked_ids = [
            _file_id(document) or source_by_chunk.get(document.doc_id)
            for document in documents
        ]
        metrics = evaluate_case(ranked_ids, set(case.expected_file_ids), payload.top_k)
        metrics["query"] = case.query
        metrics["sources"] = [
            {
                "file_id": _file_id(document) or source_by_chunk.get(document.doc_id),
                "name": accessible_by_id[file_id].name,
                "page": document.metadata.get("page_label"),
            }
            for file_id, document in (
                (_file_id(item) or source_by_chunk.get(item.doc_id), item) for item in documents
            )
            if file_id in accessible_by_id
        ][:payload.top_k]
        results.append(metrics)

    aggregate = {
        metric: sum(item[metric] for item in results) / len(results)
        for metric in ("recall_at_k", "mrr", "evidence_precision_at_k")
    }
    return {"top_k": payload.top_k, "aggregate": aggregate, "results": results}
