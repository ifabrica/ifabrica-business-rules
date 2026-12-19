"""Entrypoint do CLI `ifabrica`."""

from __future__ import annotations

import typer

from ifabrica import __version__
from ifabrica.cli.commands.approve import approve_cmd, reject_cmd
from ifabrica.cli.commands.consultar import consultar_cmd
from ifabrica.cli.commands.db import db_migrate_cmd, db_seed_cmd
from ifabrica.cli.commands.historico import historico_cmd
from ifabrica.cli.commands.misc import diff_cmd, impacto_cmd, install_hooks_cmd
from ifabrica.cli.commands.propose import propose_cmd
from ifabrica.cli.commands.token import token_issue_cmd
from ifabrica.cli.commands.validate import validate_cmd

app = typer.Typer(
    name="ifabrica",
    help="Governança de regras de negócio assistida por IA: CLI + cliente MCP.",
    no_args_is_help=True,
    add_completion=False,
)

token_app = typer.Typer(
    help="Tokens de aprovação humana (emitidos fora do canal do modelo).", no_args_is_help=True
)
db_app = typer.Typer(help="Migrações e carga inicial do PostgreSQL.", no_args_is_help=True)
app.add_typer(token_app, name="token")
app.add_typer(db_app, name="db")

# Consulta e histórico
app.command("consultar_regras", help="Consulta regras vigentes via MCP (stdio).")(consultar_cmd)
app.command("consultar-regras", hidden=True)(consultar_cmd)
app.command("historico", help="Histórico de versões de uma regra via MCP.")(historico_cmd)

# Gate
app.command("validate", help="Valida uma alteração contra as regras vigentes (fail-closed).")(validate_cmd)
app.command("install-hooks", help="Instala hooks pre-commit e pre-push.")(install_hooks_cmd)

# Ciclo de vida de regras
app.command("propose", help="Propõe uma regra ou nova versão via MCP.")(propose_cmd)
app.command("approve", help="Aprova uma proposta usando token humano.")(approve_cmd)
app.command("reject", help="Rejeita uma proposta usando token humano.")(reject_cmd)
app.command("diff", help="Diff estruturado entre versões.")(diff_cmd)
app.command("impacto", help="Impacto da regra no grafo Neo4j.")(impacto_cmd)

# Tokens
token_app.command("issue", help="Emite um token de aprovação de uso único.")(token_issue_cmd)

# Banco
db_app.command("migrate", help="Aplica migrações SQL pendentes.")(db_migrate_cmd)
db_app.command("seed", help="Carrega regras seed (YAML/JSON).")(db_seed_cmd)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"ifabrica {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    version: bool = typer.Option(
        False, "--version", callback=_version_callback, is_eager=True, help="Mostra a versão."
    ),
) -> None:
    """ifabrica-business-rules — regras versionadas, Temporal RAG e gate em git hooks."""


if __name__ == "__main__":
    app()
