def evaluate_case(retrieved_ids: list[str], expected_ids: set[str], top_k: int) -> dict:
    ranked = []
    seen = set()
    for file_id in retrieved_ids:
        if file_id and file_id not in seen:
            ranked.append(file_id)
            seen.add(file_id)
    top = ranked[:top_k]
    hits = expected_ids.intersection(top)
    reciprocal_rank = next(
        (1 / rank for rank, file_id in enumerate(ranked, start=1) if file_id in expected_ids),
        0.0,
    )
    return {
        "recall_at_k": len(hits) / len(expected_ids),
        "mrr": reciprocal_rank,
        "evidence_precision_at_k": len(hits) / len(top) if top else 0.0,
        "retrieved_file_ids": top,
    }
