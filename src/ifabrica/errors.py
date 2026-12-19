"""Erros padronizados do domínio (Seção 6.2 do plano)."""

from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    BLOCK_NOT_PERMITTED = "BLOCK_NOT_PERMITTED"
    VALIDATION_REQUIRED = "VALIDATION_REQUIRED"
    RULE_NOT_FOUND = "RULE_NOT_FOUND"
    VERSION_NOT_FOUND = "VERSION_NOT_FOUND"
    APPROVAL_TOKEN_INVALID = "APPROVAL_TOKEN_INVALID"
    PROPOSAL_NOT_FOUND = "PROPOSAL_NOT_FOUND"
    DB_UNAVAILABLE = "DB_UNAVAILABLE"
    GRAPH_UNAVAILABLE = "GRAPH_UNAVAILABLE"
    EMBEDDING_UNAVAILABLE = "EMBEDDING_UNAVAILABLE"
    INVALID_CONTENT = "INVALID_CONTENT"
    CONFLICT_DETECTED = "CONFLICT_DETECTED"
    GATE_BYPASS_ATTEMPT = "GATE_BYPASS_ATTEMPT"


class IfabricaError(Exception):
    """Erro com código padronizado; vira `ToolError("CODE: mensagem")` no MCP."""

    def __init__(self, code: ErrorCode | str, message: str = "") -> None:
        self.code = str(code)
        self.message = message or self.code
        super().__init__(f"{self.code}: {self.message}")


def format_tool_error(err: IfabricaError | Exception) -> str:
    if isinstance(err, IfabricaError):
        return f"{err.code}: {err.message}"
    return f"INTERNAL_ERROR: {err}"
