"""Configuração central (env vars `IFABRICA_*`)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

EmbeddingProviderName = Literal["auto", "fastembed", "api", "disabled"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="IFABRICA_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # --- Armazenamento -----------------------------------------------------
    database_url: str = "postgresql://ifabrica:ifabrica@localhost:5433/ifabrica"
    readonly_database_url: str | None = None
    mcp_readonly: bool = Field(
        default=False,
        validation_alias=AliasChoices("IFABRICA_MCP_READONLY", "MCP_READONLY"),
    )
    db_connect_timeout: int = 3

    # --- Grafo (Fase 2) -----------------------------------------------------
    neo4j_url: str = "bolt://localhost:7688"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "ifabrica-dev"
    neo4j_connect_timeout: float = 2.0

    # --- Embeddings ---------------------------------------------------------
    embedding_provider: EmbeddingProviderName = "auto"
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"
    embedding_dim: int = 768
    embedding_cache_dir: str | None = None
    embedding_api_base_url: str = "https://api.openai.com/v1"
    embedding_api_key: str | None = None
    embedding_api_model: str = "text-embedding-3-small"
    embedding_api_dim: int | None = None
    embedding_timeout: float = 20.0

    # --- Recuperação --------------------------------------------------------
    rerank_enabled: bool = False
    reranker_model: str = "BAAI/bge-reranker-base"
    retrieval_limit: int = 5
    retrieval_candidates: int = 50
    validation_candidate_limit: int = 100
    rrf_k: int = 60
    min_confidence: float = 0.75

    # --- Aprovação ----------------------------------------------------------
    approval_token_ttl_minutes: int = 15

    # --- CLI / cliente MCP --------------------------------------------------
    # Comando alternativo para o servidor MCP (ex.: "uvx ifabrica-business-rules-mcp").
    mcp_command: str | None = None
    mcp_client_timeout: float = 90.0

    @property
    def read_database_url(self) -> str:
        """URL usada pelas ferramentas de leitura (usuário `ro` quando configurado)."""
        if self.mcp_readonly and self.readonly_database_url:
            return self.readonly_database_url
        return self.database_url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
