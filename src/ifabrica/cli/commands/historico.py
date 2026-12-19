"""Comando `ifabrica historico` (via MCP)."""

from __future__ import annotations

import typer
from rich.markup import escape
from rich.table import Table

from ifabrica.cli.mcp_client import McpCallError, call_tool
from ifabrica.cli.output import console, fail, print_json


def historico_cmd(
    rule_code: str = typer.Argument(..., help="Código da regra, ex.: FIN-REFUND-001."),
    from_: str | None = typer.Option(None, "--from", help="Início do intervalo (ISO-8601)."),
    to: str | None = typer.Option(None, "--to", help="Fim do intervalo (ISO-8601)."),
    json_output: bool = typer.Option(False, "--json", help="Saída JSON."),
) -> None:
    """Mostra o histórico completo de versões de uma regra."""
    arguments: dict[str, object] = {"rule_code": rule_code}
    if from_ is not None:
        arguments["from_"] = from_
    if to is not None:
        arguments["to"] = to
    try:
        data = call_tool("historico_regra", arguments)
    except McpCallError as exc:
        fail(f"{exc.code}: {exc.message}")
        return
    if json_output:
        print_json(data)
        return
    versions = data.get("versions") or []
    console.print(
        f"[bold]{escape(str(data.get('rule_code', rule_code)))}[/bold] "
        f"[dim](domínio: {escape(str(data.get('domain', '')))})[/dim] — {len(versions)} versão(ões)"
    )
    table = Table(show_lines=True, header_style="bold")
    table.add_column("v", justify="right")
    table.add_column("status")
    table.add_column("vigência")
    table.add_column("hash")
    table.add_column("autor")
    table.add_column("regra (linguagem natural)")
    for item in versions:
        valid_from = str(item.get("valid_from") or "")[:10]
        valid_to = item.get("valid_to")
        vigencia = f"{valid_from} → {str(valid_to)[:10]}" if valid_to else f"{valid_from} → vigente"
        table.add_row(
            str(item.get("version")),
            str(item.get("status")),
            vigencia,
            str(item.get("content_hash", ""))[:12] + "…",
            str(item.get("author", "")),
            escape(str(item.get("natural_language", ""))),
        )
    console.print(table)
