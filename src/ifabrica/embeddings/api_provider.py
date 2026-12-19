"""Provider de embeddings via API OpenAI-compatible (`/embeddings`)."""

from __future__ import annotations

from typing import Any

import httpx

from ifabrica.config import Settings
from ifabrica.errors import ErrorCode, IfabricaError


class APIProvider:
    name = "api"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        dimension: int,
        timeout: float = 20.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.dimension = dimension
        self.timeout = timeout

    @classmethod
    def from_settings(cls, settings: Settings) -> APIProvider:
        dimension = settings.embedding_api_dim or settings.embedding_dim
        return cls(
            base_url=settings.embedding_api_base_url,
            api_key=settings.embedding_api_key or "",
            model=settings.embedding_api_model,
            dimension=dimension,
            timeout=settings.embedding_timeout,
        )

    def _request(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        payload: dict[str, Any] = {"model": self.model, "input": texts}
        if self.dimension:
            payload["dimensions"] = self.dimension
        try:
            response = httpx.post(
                f"{self.base_url}/embeddings",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=payload,
                timeout=self.timeout,
            )
            response.raise_for_status()
            data = response.json()["data"]
        except Exception as exc:
            raise IfabricaError(
                ErrorCode.EMBEDDING_UNAVAILABLE, f"falha na API de embeddings: {exc}"
            ) from exc
        ordered = sorted(data, key=lambda item: item.get("index", 0))
        vectors = [[float(x) for x in item["embedding"]] for item in ordered]
        for vector in vectors:
            if len(vector) != self.dimension:
                raise IfabricaError(
                    ErrorCode.EMBEDDING_UNAVAILABLE,
                    f"dimensão do embedding ({len(vector)}) difere do esperado ({self.dimension})",
                )
        return vectors

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._request(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._request([text])[0]
