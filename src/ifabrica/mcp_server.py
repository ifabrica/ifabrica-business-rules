"""Servidor MCP `ifabrica-business-rules` (FastMCP).

Transporte padrão: stdio (`ifabrica-business-rules-mcp`). Também suporta HTTP:
`ifabrica-business-rules-mcp --transport http --port 8765`.

Toda ferramenta propaga erros padronizados como `ToolError("CODIGO: mensagem")`.
"""

from __future__ import annotations

import argparse
import os
from typing import Annotated, Any

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from ifabrica import __version__
from ifabrica.errors import IfabricaError, format_tool_error
from ifabrica.tools.aprovar import aprovar_regra as _aprovar_regra
from ifabrica.tools.aprovar import rejeitar_regra as _rejeitar_regra
from ifabrica.tools.consultar import consultar_regras as _consultar_regras
from ifabrica.tools.diff import diff_regras as _diff_regras
from ifabrica.tools.historico import historico_regra as _historico_regra
from ifabrica.tools.impacto import impacto_regra as _impacto_regra
from ifabrica.tools.propor import propor_regra as _propor_regra
from ifabrica.tools.validar import validar_alteracao as _validar_alteracao

INSTRUCTIONS = """Servidor MCP de governança de regras de negócio versionadas.

- Regras são filtradas temporalmente (vigência em `as_of`, default agora) ANTES do ranking
  híbrido (BM25 + pgvector com fusão RRF). Nunca retorne regras fora da vigência.
- Toda decisão cita `rule_code`, `version` e `content_hash` e gera um manifesto de decisão.
- `validar_alteracao` é fail-closed: sem banco, retorna BLOCK.
- O agente NUNCA aprova regras sozinho: `aprovar_regra`/`rejeitar_regra` exigem token emitido
  por um humano via CLI (`ifabrica token issue`), fora do canal do modelo.
"""

mcp = FastMCP(
    name="ifabrica-business-rules",
    instructions=INSTRUCTIONS,
    version=__version__,
    mask_error_details=False,
)

_READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}
_WRITE = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False}


def _call(fn, *args: Any, **kwargs: Any) -> dict[str, Any]:
    try:
        return fn(*args, **kwargs)
    except IfabricaError as exc:
        raise ToolError(format_tool_error(exc)) from exc


@mcp.tool(name="consultar_regras", annotations=_READ_ONLY)
def consultar_regras(
    query: str,
    domain: str | None = None,
    as_of: str | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    """Consulta regras de negócio vigentes em `as_of` (ISO-8601, default agora).

    Usa pré-filtro temporal rígido + busca híbrida (BM25 + dense, fusão RRF) e reranker
    opcional. Retorna `{rules: [{code, version, natural_language, content, valid_from,
    valid_to, content_hash, score, domain}], manifest_id}`. Sem embeddings disponíveis,
    degrada para BM25 e registra `embedding_unavailable: true`.
    """
    return _call(_consultar_regras, query=query, domain=domain, as_of=as_of, limit=limit)


@mcp.tool(name="validar_alteracao", annotations=_READ_ONLY)
def validar_alteracao(
    description: str,
    affected_files: list[str] | None = None,
    domain: str | None = None,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Valida uma alteração proposta contra as regras vigentes.

    Retorna `{decision: "PASS"|"WARN"|"BLOCK", violations, warnings, manifest_id}`.
    `violations`/`warnings` citam `{rule_code, version, content_hash, reason, severity,
    confidence, natural_language, valid_from}`. Falha fechada: se o banco estiver
    indisponível retorna `decision: "BLOCK"` com `errors[].code = "DB_UNAVAILABLE"`.
    """
    return _call(
        _validar_alteracao,
        description=description,
        affected_files=affected_files,
        domain=domain,
        as_of=as_of,
    )


@mcp.tool(name="propor_regra", annotations=_WRITE)
def propor_regra(
    rule_code: str,
    domain: str,
    content: dict[str, Any],
    natural_language: str,
    justification: str,
    source_ref: str | None = None,
) -> dict[str, Any]:
    """Propõe uma nova regra ou uma nova versão (status `proposed`, ainda não vigente).

    `content` segue o schema declarativo `{severity, condition, action, exceptions?}`.
    Retorna `{proposal_id, status: "proposed", version, content_hash}`. A ativação exige
    aprovação humana via `aprovar_regra` com token emitido fora do canal do modelo.
    """

    def call() -> dict[str, Any]:
        return _propor_regra(
            rule_code=rule_code,
            domain=domain,
            content=content,
            natural_language=natural_language,
            justification=justification,
            source_ref=source_ref,
        )

    return _call(call)


@mcp.tool(name="aprovar_regra", annotations=_WRITE)
def aprovar_regra(proposal_id: str, approver: str, token: str) -> dict[str, Any]:
    """Ativa a versão proposta usando um token humano de uso único (`ifabrica token issue`).

    A versão ativa anterior vira `superseded` com `valid_to = agora`. Retorna
    `{version, status: "active", rule_code, content_hash}`.
    """
    return _call(_aprovar_regra, proposal_id=proposal_id, approver=approver, token=token)


@mcp.tool(name="rejeitar_regra", annotations=_WRITE)
def rejeitar_regra(proposal_id: str, approver: str, reason: str, token: str) -> dict[str, Any]:
    """Rejeita uma proposta com token humano de uso único; a versão fica `rejected`."""
    return _call(
        _rejeitar_regra,
        proposal_id=proposal_id,
        approver=approver,
        reason=reason,
        token=token,
    )


@mcp.tool(name="historico_regra", annotations=_READ_ONLY)
def historico_regra(
    rule_code: str,
    from_: Annotated[str | None, Field(alias="from")] = None,
    to: str | None = None,
) -> dict[str, Any]:
    """Histórico completo de versões da regra (vigência, status, autor, hash, conteúdo).

    Os filtros opcionais `from_`/`to` (ISO-8601) selecionam versões cuja janela de
    vigência `[valid_from, valid_to)` se sobrepõe ao intervalo informado.
    """
    return _call(_historico_regra, rule_code=rule_code, from_=from_, to=to)


@mcp.tool(name="impacto_regra", annotations=_READ_ONLY)
def impacto_regra(rule_code: str, depth: int = 2) -> dict[str, Any]:
    """Dependências diretas e transitivas da regra no grafo Neo4j (até `depth` hops)."""
    return _call(_impacto_regra, rule_code=rule_code, depth=depth)


@mcp.tool(name="diff_regras", annotations=_READ_ONLY)
def diff_regras(rule_code: str, version_a: int, version_b: int) -> dict[str, Any]:
    """Diff estruturado entre duas versões: `{changes: [{field, from, to}], textual}`."""
    return _call(_diff_regras, rule_code=rule_code, version_a=version_a, version_b=version_b)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="ifabrica-business-rules-mcp",
        description="Servidor MCP ifabrica-business-rules (transporte stdio por padrão).",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default=os.environ.get("IFABRICA_MCP_TRANSPORT", "stdio"),
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    if args.transport == "stdio":
        mcp.run(transport="stdio", show_banner=False)
    else:
        mcp.run(transport="http", host=args.host, port=args.port, show_banner=False)


if __name__ == "__main__":
    main()
