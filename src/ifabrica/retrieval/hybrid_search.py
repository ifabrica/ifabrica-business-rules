"""Recuperação Temporal RAG: pré-filtro temporal + busca híbrida BM25/dense com RRF."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from ifabrica.retrieval.temporal_filter import TemporalFilter

_TOKEN_RE = re.compile(r"[0-9A-Za-zÀ-ÖØ-öø-ÿ_]+")


def build_tsquery(query: str) -> str | None:
    """Monta uma tsquery OR a partir dos termos alfanuméricos (evita AND excessivo)."""
    tokens = _TOKEN_RE.findall(query or "")
    if not tokens:
        return None
    return " | ".join(f"'{token.replace(chr(39), chr(39) * 2)}'" for token in tokens)


def vector_literal(vector: list[float]) -> str:
    """Literal textual aceito pelo pgvector (`[0.1,0.2,...]`)."""
    return "[" + ",".join(f"{float(x):.8g}" for x in vector) + "]"


def _row_to_rule(row: dict[str, Any]) -> dict[str, Any]:
    valid_from = row["valid_from"]
    valid_to = row["valid_to"]
    return {
        "code": row["code"],
        "domain": row["domain"],
        "version": row["version"],
        "natural_language": row["natural_language"],
        "content": row["content"],
        "valid_from": valid_from.isoformat() if isinstance(valid_from, datetime) else valid_from,
        "valid_to": valid_to.isoformat() if isinstance(valid_to, datetime) else valid_to,
        "content_hash": row["content_hash"],
        "status": row["status"],
        "score": round(float(row["score"]), 6),
    }


def hybrid_search(
    conn: Any,
    *,
    query: str,
    temporal: TemporalFilter,
    limit: int = 5,
    candidates: int = 50,
    rrf_k: int | None = None,
    query_embedding: list[float] | None = None,
) -> list[dict[str, Any]]:
    """Executa pré-filtro temporal e fusão RRF entre ranking lexical (BM25) e vetorial.

    O embedding da consulta é opcional; sem ele a busca degrada para lexical.
    Retorna as regras ordenadas por score, já dentro da vigência de `temporal.as_of`.
    """
    limit = max(1, int(limit))
    candidates = max(limit, int(candidates))
    k = 60 if rrf_k is None else int(rrf_k)
    where_sql, params = temporal.where()
    params.update(
        {
            "query": query,
            "tsquery": build_tsquery(query),
            "like": f"%{(query or '').strip().lower()}%",
            "candidates": candidates,
            "limit": limit,
            "rrf_k": k,
        }
    )

    filtered_cte = f"""
        filtered AS (
            SELECT rv.id, rv.version, rv.natural_language, rv.content, rv.valid_from, rv.valid_to,
                   rv.content_hash, rv.status, r.code, r.domain, rv.embedding, rv.search_vector,
                   CASE WHEN %(tsquery)s::text IS NULL THEN 0::real
                        ELSE ts_rank_cd(rv.search_vector, to_tsquery('portuguese', %(tsquery)s::text))
                   END AS lexical_rank,
                   CASE WHEN lower(rv.natural_language) LIKE %(like)s
                          OR lower(r.code) LIKE %(like)s
                        THEN 1 ELSE 0 END AS substring_hit
            FROM rule_versions rv
            JOIN business_rules r ON r.id = rv.rule_id
            WHERE {where_sql}
        )"""

    lexical_cte = """
        lexical AS (
            SELECT id,
                   (lexical_rank + 0.5 * substring_hit) AS lex_score,
                   row_number() OVER (
                       ORDER BY (lexical_rank + 0.5 * substring_hit) DESC, id
                   ) AS rank
            FROM filtered
            WHERE lexical_rank > 0 OR substring_hit = 1
            ORDER BY lex_score DESC, id
            LIMIT %(candidates)s
        )"""

    if query_embedding is not None:
        params["qvec"] = vector_literal(query_embedding)
        dense_cte = """
        dense AS (
            SELECT id,
                   row_number() OVER (ORDER BY dist ASC, id) AS rank
            FROM (
                SELECT id, embedding <=> %(qvec)s::vector AS dist
                FROM filtered
                WHERE embedding IS NOT NULL
                ORDER BY embedding <=> %(qvec)s::vector
                LIMIT %(candidates)s
            ) scored
        )"""
        fused_cte = """
        fused AS (
            SELECT COALESCE(l.id, d.id) AS id,
                   COALESCE(1.0 / (%(rrf_k)s + l.rank), 0.0)
                     + COALESCE(1.0 / (%(rrf_k)s + d.rank), 0.0) AS score
            FROM lexical l
            FULL OUTER JOIN dense d ON l.id = d.id
        )"""
        ctes = f"WITH {filtered_cte}, {lexical_cte}, {dense_cte}, {fused_cte}"
    else:
        fused_cte = """
        fused AS (
            SELECT l.id, 1.0 / (%(rrf_k)s + l.rank) AS score
            FROM lexical l
        )"""
        ctes = f"WITH {filtered_cte}, {lexical_cte}, {fused_cte}"

    sql = f"""
        {ctes}
        SELECT f.score, filtered.code, filtered.domain, filtered.version, filtered.natural_language,
               filtered.content, filtered.valid_from, filtered.valid_to, filtered.content_hash,
               filtered.status
        FROM fused f
        JOIN filtered ON filtered.id = f.id
        ORDER BY f.score DESC, filtered.code
        LIMIT %(limit)s
    """
    rows = conn.execute(sql, params).fetchall()
    return [_row_to_rule(row) for row in rows]
