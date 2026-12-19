"""Reranker opcional (cross-encoder local via FastEmbed). Desligado por padrão."""

from __future__ import annotations

import threading
from typing import Any

from ifabrica.config import Settings

_model: Any | None = None
_lock = threading.Lock()


def _get_model(settings: Settings) -> Any:
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                from fastembed.rerank.cross_encoder import TextCrossEncoder

                _model = TextCrossEncoder(
                    model_name=settings.reranker_model, cache_dir=settings.embedding_cache_dir
                )
    return _model


def rerank_rules(query: str, rules: list[dict], settings: Settings) -> list[dict]:
    """Reordena regras por relevância semântica quando `IFABRICA_RERANK_ENABLED=true`.

    Qualquer falha (modelo ausente/offline) é silenciosa: mantém a ordem do RRF.
    """
    if not settings.rerank_enabled or len(rules) <= 1:
        return rules
    try:
        model = _get_model(settings)
        documents = [f"{rule['code']}: {rule['natural_language']}" for rule in rules]
        scores = [float(score) for score in model.rerank(query, documents)]
    except Exception:
        return rules
    enriched = [{**rule, "rerank_score": round(score, 6)} for rule, score in zip(rules, scores, strict=True)]
    enriched.sort(key=lambda rule: rule["rerank_score"], reverse=True)
    return enriched
