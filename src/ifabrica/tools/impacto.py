"""Tool `impacto_regra` — dependências diretas e transitivas no grafo Neo4j."""

from __future__ import annotations

from typing import Any

from ifabrica.config import Settings, get_settings
from ifabrica.errors import ErrorCode, IfabricaError
from ifabrica.storage.neo4j import impact_of_rule
from ifabrica.storage.postgres import connect, fetch_rule


def impacto_regra(
    *,
    rule_code: str,
    depth: int = 2,
    settings: Settings | None = None,
) -> dict[str, Any]:
    settings = settings or get_settings()
    code = (rule_code or "").strip()
    with connect(settings, readonly=True) as conn:
        if fetch_rule(conn, code) is None:
            raise IfabricaError(ErrorCode.RULE_NOT_FOUND, f"regra não encontrada: {rule_code}")
    return impact_of_rule(code, depth, settings)
