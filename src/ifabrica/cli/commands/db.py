"""Comandos `ifabrica db migrate` e `ifabrica db seed`."""

from __future__ import annotations

from pathlib import Path

import typer

from ifabrica.cli.output import console, fail, print_json
from ifabrica.config import get_settings
from ifabrica.errors import IfabricaError
from ifabrica.storage.postgres import apply_migrations
from ifabrica.storage.seed import seed_rules


def db_migrate_cmd(
    json_output: bool = typer.Option(False, "--json", help="Saída JSON."),
) -> None:
    """Aplica migrações SQL pendentes (idempotente)."""
    settings = get_settings()
    try:
        applied = apply_migrations(settings)
    except IfabricaError as exc:
        fail(f"{exc.code}: {exc.message}")
        return
    if json_output:
        print_json({"applied": applied, "database_url": _mask(settings.database_url)})
        return
    if applied:
        console.print(f"[green]✓ Migrações aplicadas:[/green] {', '.join(applied)}")
    else:
        console.print("[green]✓ Banco já está atualizado (nenhuma migração pendente).[/green]")


def db_seed_cmd(
    rules_dir: Path = typer.Argument(
        Path("examples/ecommerce-demo/rules"), help="Diretório com arquivos YAML/JSON de regras."
    ),
    reset: bool = typer.Option(False, "--reset", help="Trunca todas as tabelas antes de carregar."),
    no_embed: bool = typer.Option(False, "--no-embed", help="Não gerar embeddings no seed."),
    json_output: bool = typer.Option(False, "--json", help="Saída JSON."),
) -> None:
    """Carrega regras seed (projeto-exemplo). Idempotente por (rule_code, version)."""
    settings = get_settings()
    try:
        result = seed_rules(settings, rules_dir, reset=reset, embed=not no_embed)
    except IfabricaError as exc:
        fail(f"{exc.code}: {exc.message}")
        return
    result["rules_dir"] = str(rules_dir)
    if json_output:
        print_json(result)
        return
    console.print(
        f"[green]✓ Seed concluído[/green] — {result['rules_total']} regra(s), "
        f"{result['versions_total']} versão(ões) no total; "
        f"{result['rules_inserted']} regra(s) e {result['versions_inserted']} versão(ões) inseridas."
    )
    if not result["embedded"]:
        console.print(
            "[yellow]Embeddings não gerados[/yellow] (provider indisponível/desligado): "
            "a busca opera em modo lexical (BM25) e registra `embedding_unavailable: true`."
        )


def _mask(url: str) -> str:
    if "@" not in url:
        return url
    scheme, _, rest = url.partition("://")
    return f"{scheme}://***@{rest.rsplit('@', 1)[-1]}"
