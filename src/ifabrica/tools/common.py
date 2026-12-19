"""Helpers compartilhados pelas ferramentas MCP."""

from __future__ import annotations

from ifabrica.config import Settings
from ifabrica.embeddings import get_embedding_provider
from ifabrica.errors import ErrorCode, IfabricaError


def require_writable(settings: Settings) -> None:
    """Ferramentas W são bloqueadas quando o servidor roda em modo somente leitura."""
    if settings.mcp_readonly:
        raise IfabricaError(
            ErrorCode.BLOCK_NOT_PERMITTED,
            "servidor em modo somente leitura (IFABRICA_MCP_READONLY=true); "
            "ferramentas W estão desabilitadas",
        )


def try_query_embedding(settings: Settings, query: str) -> tuple[list[float] | None, bool]:
    """Tenta gerar o embedding da consulta. Retorna (vetor|None, embedding_unavailable)."""
    try:
        provider = get_embedding_provider(settings)
        if provider is None:
            return None, True
        return provider.embed_query(query), False
    except IfabricaError:
        return None, True
    except Exception:
        return None, True


def try_document_embedding(settings: Settings, text: str) -> list[float] | None:
    """Tenta gerar o embedding de uma regra; degrada silenciosamente para None."""
    try:
        provider = get_embedding_provider(settings)
        if provider is None:
            return None
        vectors = provider.embed_documents([text])
        return vectors[0] if vectors else None
    except Exception:
        return None
