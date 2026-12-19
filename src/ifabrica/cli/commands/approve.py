"""Comandos `ifabrica approve` e `ifabrica reject` (via MCP, com token humano)."""

from __future__ import annotations

import os

import typer

from ifabrica.cli.mcp_client import McpCallError, call_tool
from ifabrica.cli.output import console, fail, print_json


def _resolve_token(token: str | None) -> str:
    value = (token or os.environ.get("IFABRICA_APPROVAL_TOKEN") or "").strip()
    if not value:
        fail(
            "token de aprovação ausente. Emita no canal humano com "
            "`ifabrica token issue --approver <nome>` e passe --token (ou IFABRICA_APPROVAL_TOKEN)."
        )
    return value


def approve_cmd(
    proposal_id: str = typer.Argument(..., help="ID da proposta."),
    approver: str = typer.Option(..., "--approver", "-a", help="Nome do aprovador humano."),
    token: str | None = typer.Option(
        None, "--token", envvar="IFABRICA_APPROVAL_TOKEN", help="Token de uso único emitido pelo CLI."
    ),
    json_output: bool = typer.Option(False, "--json", help="Saída JSON."),
) -> None:
    """Aprova a proposta e ativa a nova versão."""
    value = _resolve_token(token)
    try:
        result = call_tool(
            "aprovar_regra", {"proposal_id": proposal_id, "approver": approver, "token": value}
        )
    except McpCallError as exc:
        fail(f"{exc.code}: {exc.message}")
        return
    if json_output:
        print_json(result)
        return
    console.print(
        f"[green]✓ Aprovada[/green] — {result.get('rule_code')} v{result.get('version')} "
        f"está {result.get('status')} (hash {result.get('content_hash')})."
    )


def reject_cmd(
    proposal_id: str = typer.Argument(..., help="ID da proposta."),
    approver: str = typer.Option(..., "--approver", "-a", help="Nome do aprovador humano."),
    reason: str = typer.Option(..., "--reason", "-r", help="Motivo da rejeição."),
    token: str | None = typer.Option(
        None, "--token", envvar="IFABRICA_APPROVAL_TOKEN", help="Token de uso único emitido pelo CLI."
    ),
    json_output: bool = typer.Option(False, "--json", help="Saída JSON."),
) -> None:
    """Rejeita a proposta (a versão fica `rejected`)."""
    value = _resolve_token(token)
    try:
        result = call_tool(
            "rejeitar_regra",
            {
                "proposal_id": proposal_id,
                "approver": approver,
                "reason": reason,
                "token": value,
            },
        )
    except McpCallError as exc:
        fail(f"{exc.code}: {exc.message}")
        return
    if json_output:
        print_json(result)
        return
    console.print(
        f"[yellow]✓ Rejeitada[/yellow] — proposta {result.get('proposal_id')} "
        f"({result.get('rule_code')} v{result.get('version')}, status: {result.get('status')})."
    )
