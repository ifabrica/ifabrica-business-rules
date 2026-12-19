"""Comandos auxiliares: diff, impacto, install-hooks."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.markup import escape

from ifabrica.cli.hooks import install_hooks
from ifabrica.cli.mcp_client import McpCallError, call_tool
from ifabrica.cli.output import console, fail, print_json
from ifabrica.errors import IfabricaError


def diff_cmd(
    rule_code: str = typer.Argument(..., help="Código da regra."),
    version_a: int = typer.Argument(..., help="Versão de origem."),
    version_b: int = typer.Argument(..., help="Versão de destino."),
    json_output: bool = typer.Option(False, "--json", help="Saída JSON."),
) -> None:
    """Diff estruturado entre duas versões de uma regra."""
    try:
        result = call_tool(
            "diff_regras",
            {"rule_code": rule_code, "version_a": version_a, "version_b": version_b},
        )
    except McpCallError as exc:
        fail(f"{exc.code}: {exc.message}")
        return
    if json_output:
        print_json(result)
        return
    changes = result.get("changes") or []
    console.print(f"[bold]{escape(rule_code)}[/bold] v{version_a} → v{version_b}: {len(changes)} mudança(s)")
    for line in result.get("textual") or []:
        console.print(f"  • {escape(str(line))}")
    if not changes:
        console.print("  [dim](sem diferenças)[/dim]")


def impacto_cmd(
    rule_code: str = typer.Argument(..., help="Código da regra."),
    depth: int = typer.Option(2, "--depth", min=1, max=5, help="Profundidade no grafo."),
    json_output: bool = typer.Option(False, "--json", help="Saída JSON."),
) -> None:
    """Consulta dependências da regra no grafo Neo4j (Fase 2)."""
    try:
        result = call_tool("impacto_regra", {"rule_code": rule_code, "depth": depth})
    except McpCallError as exc:
        fail(f"{exc.code}: {exc.message}")
        return
    if json_output:
        print_json(result)
        return
    direct = result.get("direct") or []
    transitive = result.get("transitive") or []
    console.print(f"[bold]{escape(rule_code)}[/bold] — impacto (profundidade {depth})")
    console.print(f"  Diretas ({len(direct)}):")
    for item in direct:
        console.print(f"    • {escape(str(item.get('code')))} [{escape(str(item.get('relationship')))}]")
    console.print(f"  Transitivas ({len(transitive)}):")
    for item in transitive:
        console.print(
            f"    • {escape(str(item.get('code')))} (depth {item.get('depth')}, "
            f"{escape(' → '.join(item.get('relationships') or []))})"
        )


def install_hooks_cmd(
    project: Path = typer.Option(Path("."), "--project", "-p", help="Repositório git alvo."),
    force: bool = typer.Option(False, "--force", help="Sobrescreve hooks existentes não gerenciados."),
) -> None:
    """Instala os hooks pre-commit e pre-push no repositório informado."""
    try:
        result = install_hooks(project, force=force)
    except IfabricaError as exc:
        fail(f"{exc.code}: {exc.message}")
        return
    console.print(f"[green]✓ Hooks instalados[/green] em {result.hooks_dir}")
    for path in result.installed:
        console.print(f"  • {path}")
    for backup in result.backups:
        console.print(f"  [yellow]backup:[/yellow] {backup}")
