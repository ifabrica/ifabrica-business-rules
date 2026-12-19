"""Tool `propor_regra` — cria proposta de nova regra ou nova versão."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from ifabrica.config import Settings, get_settings
from ifabrica.domain.hashing import canonical_content_hash
from ifabrica.domain.identifiers import validate_domain, validate_rule_code
from ifabrica.domain.models import validate_rule_content
from ifabrica.errors import ErrorCode, IfabricaError
from ifabrica.storage.postgres import connect, create_proposal
from ifabrica.tools.common import require_writable, try_document_embedding


def propor_regra(
    *,
    rule_code: str,
    domain: str,
    content: dict[str, Any],
    natural_language: str,
    justification: str,
    source_ref: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Valida o conteúdo declarativo e registra a proposta (status `proposed`, não ativa)."""
    settings = settings or get_settings()
    require_writable(settings)

    code = validate_rule_code(rule_code)
    clean_domain = validate_domain(domain)
    if not isinstance(content, dict):
        raise IfabricaError(ErrorCode.INVALID_CONTENT, "content deve ser um objeto JSON")
    try:
        parsed = validate_rule_content(content)
    except ValidationError as exc:
        details = "; ".join(f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors())
        raise IfabricaError(ErrorCode.INVALID_CONTENT, f"conteúdo da regra inválido: {details}") from exc
    normalized_content = parsed.model_dump(mode="json")

    nl = (natural_language or "").strip()
    if not nl:
        raise IfabricaError(ErrorCode.INVALID_CONTENT, "natural_language não pode ser vazio")
    just = (justification or "").strip()
    if not just:
        raise IfabricaError(ErrorCode.INVALID_CONTENT, "justification não pode ser vazia")

    content_hash = canonical_content_hash(code, clean_domain, normalized_content, nl)
    embedding = try_document_embedding(settings, nl)
    author = "mcp:propor_regra"
    with connect(settings) as conn:
        result = create_proposal(
            conn,
            rule_code=code,
            domain=clean_domain,
            content=normalized_content,
            natural_language=nl,
            content_hash=content_hash,
            justification=just,
            source_ref=source_ref,
            author=author,
            embedding=embedding,
        )
    result["embedding_stored"] = embedding is not None
    return result
