"""Provedores de embeddings (FastEmbed local e API OpenAI-compatible)."""

from __future__ import annotations

from typing import Protocol

from ifabrica.config import Settings
from ifabrica.embeddings.api_provider import APIProvider
from ifabrica.embeddings.fastembed_provider import FastEmbedProvider
from ifabrica.errors import ErrorCode, IfabricaError


class EmbeddingProvider(Protocol):
    name: str
    dimension: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def get_embedding_provider(settings: Settings) -> EmbeddingProvider | None:
    """Resolve o provider configurado.

    Retorna `None` quando `IFABRICA_EMBEDDING_PROVIDER=disabled`.
    Levanta `IfabricaError(EMBEDDING_UNAVAILABLE)` quando o provider não pode ser usado;
    os chamadores devem degradar para BM25 registrando `embedding_unavailable: true`.
    """
    provider = settings.embedding_provider
    if provider == "disabled":
        return None
    if provider == "fastembed":
        return FastEmbedProvider(
            model_name=settings.embedding_model,
            dimension=settings.embedding_dim,
            cache_dir=settings.embedding_cache_dir,
        )
    if provider == "api":
        if not settings.embedding_api_key:
            raise IfabricaError(
                ErrorCode.EMBEDDING_UNAVAILABLE,
                "IFABRICA_EMBEDDING_PROVIDER=api requer IFABRICA_EMBEDDING_API_KEY",
            )
        return APIProvider.from_settings(settings)
    # auto: FastEmbed local tem prioridade; API é fallback se houver chave.
    try:
        import fastembed  # noqa: F401
    except Exception as exc:  # pragma: no cover - fastembed é dependência base
        if settings.embedding_api_key:
            return APIProvider.from_settings(settings)
        raise IfabricaError(
            ErrorCode.EMBEDDING_UNAVAILABLE,
            f"FastEmbed indisponível ({exc}) e nenhuma API configurada",
        ) from exc
    return FastEmbedProvider(
        model_name=settings.embedding_model,
        dimension=settings.embedding_dim,
        cache_dir=settings.embedding_cache_dir,
    )


__all__ = [
    "APIProvider",
    "EmbeddingProvider",
    "FastEmbedProvider",
    "get_embedding_provider",
]
