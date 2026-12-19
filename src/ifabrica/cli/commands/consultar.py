"""Comando `ifabrica consultar_regras` (via MCP)."""

from __future__ import annotations

import typer
from rich.markup import escape

from ifabrica.cli.mcp_client import McpCallError, call_tool
from ifabrica.cli.output import console, fail, print_json


def consultar_cmd(
    query: str = typer.Option(..., "--query", "-q", help="Consulta em linguagem natural."),
    domain: str | None = typer.Option(None, "--domain", help="Restringe a um domínio."),
    as_of: str | None = typer.Option(
        None, "--as-of", help="Data/hora de referência (ISO-8601). Default: agora."
    ),
    limit: int = typer.Option(5, "--limit", min=1, max=50, help="Máximo de regras."),
    json_output: bool = typer.Option(False, "--json", help="Saída JSON."),
) -> None:
    """Consulta regras vigentes via servidor MCP (stdio)."""
    try:
        data = call_tool(
            "consultar_regras",
            {"query": query, "domain": domain, "as_of": as_of, "limit": limit},
        )
    except McpCallError as exc:
        fail(f"{exc.code}: {exc.message}")
        return
    if json_output:
        print_json(data)
        return
    rules = data.get("rules") or []
    if not rules:
        console.print(f"[yellow]Nenhuma regra vigente encontrada[/yellow] para {escape(query)!r}.")
    for index, rule in enumerate(rules, start=1):
        valid_from = str(rule.get("valid_from") or "")[:10]
        valid_to = rule.get("valid_to")
        vigencia = f"{valid_from} → {str(valid_to)[:10]}" if valid_to else f"desde {valid_from} (vigente)"
        console.print(
            f"[bold]{index}. {escape(rule['code'])} v{rule['version']}[/bold] "
            f"[dim]({escape(rule.get('domain', ''))})[/dim]  score={rule.get('score')}  {vigencia}"
        )
        console.print(f"   {escape(rule.get('natural_language', ''))}")
        console.print(
            f"   [dim]hash={rule.get('content_hash', '')[:16]}…  manifest={data.get('manifest_id')}[/dim]"
        )
    if rules:
        mode = data.get("retrieval_mode", "lexical")
        degraded = (
            " [yellow](embeddings indisponíveis: fallback BM25)[/yellow]"
            if data.get("embedding_unavailable")
            else ""
        )
        console.print(f"\n[dim]Modo: {mode}{degraded} · manifest: {data.get('manifest_id')}[/dim]")
