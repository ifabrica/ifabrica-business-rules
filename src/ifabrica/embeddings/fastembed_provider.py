"""Embeddings locais via FastEmbed (ONNX), com carregamento tardio do modelo."""

from __future__ import annotations

import threading
from typing import Any

from ifabrica.errors import ErrorCode, IfabricaError


class FastEmbedProvider:
    name = "fastembed"

    def __init__(self, model_name: str, dimension: int, cache_dir: str | None = None) -> None:
        self.model_name = model_name
        self.dimension = dimension
        self.cache_dir = cache_dir
        self._model: Any | None = None
        self._lock = threading.Lock()

    def _get_model(self) -> Any:
        if self._model is None:
            with self._lock:
                if self._model is None:
                    try:
                        from fastembed import TextEmbedding

                        self._model = TextEmbedding(model_name=self.model_name, cache_dir=self.cache_dir)
                    except Exception as exc:
                        raise IfabricaError(
                            ErrorCode.EMBEDDING_UNAVAILABLE,
                            f"falha ao carregar FastEmbed '{self.model_name}': {exc}",
                        ) from exc
        return self._model

    def _check_dim(self, vector: list[float]) -> list[float]:
        if len(vector) != self.dimension:
            raise IfabricaError(
                ErrorCode.EMBEDDING_UNAVAILABLE,
                f"dimensão do embedding ({len(vector)}) difere de IFABRICA_EMBEDDING_DIM ({self.dimension})",
            )
        return vector

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._get_model()
        try:
            with self._lock:
                raw = list(model.passage_embed(texts))
        except IfabricaError:
            raise
        except Exception as exc:
            raise IfabricaError(ErrorCode.EMBEDDING_UNAVAILABLE, f"falha ao gerar embeddings: {exc}") from exc
        return [self._check_dim([float(x) for x in vec]) for vec in raw]

    def embed_query(self, text: str) -> list[float]:
        model = self._get_model()
        try:
            with self._lock:
                raw = next(iter(model.query_embed([text])))
        except IfabricaError:
            raise
        except Exception as exc:
            raise IfabricaError(
                ErrorCode.EMBEDDING_UNAVAILABLE, f"falha ao gerar embedding da consulta: {exc}"
            ) from exc
        return self._check_dim([float(x) for x in raw])
