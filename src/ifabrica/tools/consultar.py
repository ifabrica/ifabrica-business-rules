"""Tool `consultar_regras` — busca temporal híbrida com manifesto."""

from __future__ import annotations

import uuid
from typing import Any

from ifabrica.config import Settings, get_settings
from ifabrica.errors import ErrorCode, IfabricaError
from ifabrica.manifest.recorder import record_manifest, rules_used_entries
from ifabrica.retrieval.hybrid_search import hybrid_search
from ifabrica.retrieval.reranker import rerank_rules
from ifabrica.retrieval.temporal_filter import TemporalFilter
from ifabrica.storage.postgres import connect
from ifabrica.tools.common import try_query_embedding


def consultar_regras(
    *,
    query: str,
    domain: str | None = None,
    as_of: str | None = None,
    limit: int = 5,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Consulta regras vigentes em `as_of` (default agora) via pré-filtro + busca híbrida."""
    settings = settings or get_settings()
    query = (query or "").strip()
    if not query:
        raise IfabricaError(ErrorCode.INVALID_CONTENT, "query não pode ser vazia")
    limit = max(1, min(int(limit), 50))
    temporal = TemporalFilter.create(as_of, [domain] if domain else None)
    query_vector, embedding_unavailable = try_query_embedding(settings, query)
    mode = "hybrid" if query_vector is not None else "lexical"
    context = {
        "kind": "query",
        "query": query,
        "domain": domain,
        "as_of": temporal.as_of.isoformat(),
        "limit": limit,
        "retrieval_mode": mode,
        "embedding_unavailable": embedding_unavailable,
    }
    if settings.mcp_readonly:
        # Em modo somente leitura não escrevemos o manifesto no banco; o id é efêmero.
        with connect(settings, readonly=True) as conn:
            rules = _search(conn, settings, query, temporal, limit, query_vector)
        return {
            "rules": rules,
            "manifest_id": str(uuid.uuid4()),
            "manifest_persisted": False,
            "retrieval_mode": mode,
            "embedding_unavailable": embedding_unavailable,
        }
    with connect(settings) as conn:
        rules = _search(conn, settings, query, temporal, limit, query_vector)
        with conn.transaction():
            manifest_id = record_manifest(
                conn, context=context, rules_used=rules_used_entries(rules), decision="PASS"
            )
    return {
        "rules": rules,
        "manifest_id": manifest_id,
        "manifest_persisted": True,
        "retrieval_mode": mode,
        "embedding_unavailable": embedding_unavailable,
    }


def _search(
    conn: Any,
    settings: Settings,
    query: str,
    temporal: TemporalFilter,
    limit: int,
    query_vector: list[float] | None,
) -> list[dict[str, Any]]:
    rules = hybrid_search(
        conn,
        query=query,
        temporal=temporal,
        limit=limit,
        candidates=settings.retrieval_candidates,
        rrf_k=settings.rrf_k,
        query_embedding=query_vector,
    )
    return rerank_rules(query, rules, settings)
