"""Comando `ifabrica token issue` — emite token de aprovação fora do canal do modelo."""

from __future__ import annotations

import typer

from ifabrica.cli.output import console, fail, print_json
from ifabrica.config import get_settings
from ifabrica.errors import IfabricaError
from ifabrica.storage.postgres import connect, issue_approval_token


def token_issue_cmd(
    approver: str = typer.Option(..., "--approver", "-a", help="Humano que poderá aprovar/rejeitar."),
    ttl_minutes: int | None = typer.Option(
        None, "--ttl-minutes", help="Validade em minutos (default: IFABRICA_APPROVAL_TOKEN_TTL_MINUTES)."
    ),
    json_output: bool = typer.Option(False, "--json", help="Saída JSON."),
) -> None:
    """Emite um token de uso único, armazenado apenas como hash SHA-256."""
    settings = get_settings()
    ttl = ttl_minutes if ttl_minutes is not None else settings.approval_token_ttl_minutes
    try:
        with connect(settings) as conn:
            result = issue_approval_token(conn, approver=approver, ttl_minutes=ttl)
    except IfabricaError as exc:
        fail(f"{exc.code}: {exc.message}")
        return
    if json_output:
        print_json(result)
        return
    console.print("[bold yellow]⚠ Copie o token agora: ele não será exibido novamente.[/bold yellow]")
    console.print(f"Token:      [bold]{result['token']}[/bold]")
    console.print(f"Aprovador:  {result['approver']}")
    console.print(f"Expira em:  {result['expires_at']} ({result['ttl_minutes']} min)")
    console.print(
        f"\nUse com:\n  ifabrica approve <PROPOSAL_ID> --approver {result['approver']} --token <TOKEN>"
    )
