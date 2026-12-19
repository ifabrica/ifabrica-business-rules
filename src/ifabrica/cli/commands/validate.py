"""Comando `ifabrica validate` — gate executável (pre-commit / pre-push)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import typer
from rich.markup import escape

from ifabrica.cli.mcp_client import McpCallError, call_tool
from ifabrica.cli.output import (
    audit_bypass,
    console,
    git_actor,
    ifabrica_bypass_enabled,
    print_json,
    render_decision,
    write_fallback_manifest,
)
from ifabrica.gate.common import ChangeContext, GateContextError
from ifabrica.gate.pre_commit import collect_staged_context
from ifabrica.gate.pre_push import collect_range_context


def _collect(
    project: Path,
    *,
    staged: bool,
    range_spec: str | None,
    description: str | None,
    files: list[str] | None,
) -> ChangeContext:
    if staged and range_spec:
        raise GateContextError("use --staged OU --range, não ambos")
    if staged:
        return collect_staged_context(project, description_override=description)
    if range_spec:
        return collect_range_context(project, range_spec, description_override=description)
    description = (description or "").strip()
    if not description:
        raise GateContextError("informe --staged, --range A..B ou --description")
    context = ChangeContext(description=description, affected_files=list(files or []))
    return context


def validate_cmd(
    staged: bool = typer.Option(False, "--staged", help="Valida as alterações em stage (pre-commit)."),
    range_spec: str | None = typer.Option(
        None, "--range", help="Valida o intervalo git A..B (pre-push), ex.: origin/main..HEAD."
    ),
    description: str | None = typer.Option(
        None, "--description", "-d", help="Descrição explícita da alteração."
    ),
    files: list[str] | None = typer.Option(
        None, "--file", help="Arquivo afetado (repetível; use com --description)."
    ),
    domain: str | None = typer.Option(None, "--domain", help="Restringe a um domínio."),
    as_of: str | None = typer.Option(None, "--as-of", help="Referência temporal ISO-8601."),
    json_output: bool = typer.Option(False, "--json", help="Saída JSON."),
    project: Path = typer.Option(Path("."), "--project", "-p", help="Raiz do repositório git."),
) -> None:
    """Valida uma alteração contra as regras de negócio vigentes (gate fail-closed)."""
    project = project.resolve()
    actor = git_actor(project)

    if ifabrica_bypass_enabled():
        where = audit_bypass(
            project,
            actor=actor,
            payload={
                "mode": "staged" if staged else ("range" if range_spec else "manual"),
                "range": range_spec,
                "project": str(project),
            },
        )
        console.print(
            "[bold yellow]⚠ ifabrica: IFABRICA_BYPASS ativo[/bold yellow] — validação ignorada. "
            f"Evento GATE_BYPASS_ATTEMPT auditado em: {escape(where)}"
        )
        raise typer.Exit(0)

    try:
        context = _collect(
            project, staged=staged, range_spec=range_spec, description=description, files=files
        )
    except GateContextError as exc:
        fallback_manifest = write_fallback_manifest(
            project,
            error_code="GATE_CONTEXT_ERROR",
            error_message=str(exc),
            description=description or "",
            affected_files=list(files or []),
            domain=domain,
            as_of=as_of,
        )
        failure_result: dict[str, Any] = {
            "decision": "BLOCK",
            "violations": [],
            "warnings": [],
            "manifest_id": None,
            "errors": [{"code": "GATE_CONTEXT_ERROR", "message": str(exc)}],
        }
        if json_output:
            print_json(failure_result)
        else:
            render_decision(failure_result, fallback_manifest=fallback_manifest)
        raise typer.Exit(1) from exc

    if context.is_empty:
        if json_output:
            print_json({"decision": "PASS", "violations": [], "warnings": [], "evaluated_rules": 0})
        raise typer.Exit(0)

    arguments = {
        "description": context.description,
        "affected_files": context.affected_files,
        "domain": domain,
        "as_of": as_of,
    }
    fallback: Path | None = None
    result: dict[str, Any]
    try:
        result = call_tool("validar_alteracao", arguments)
    except McpCallError as exc:
        result = {
            "decision": "BLOCK",
            "violations": [],
            "warnings": [],
            "manifest_id": None,
            "errors": [{"code": exc.code, "message": exc.message}],
        }
        fallback = write_fallback_manifest(
            project,
            error_code=exc.code,
            error_message=exc.message,
            description=context.description,
            affected_files=context.affected_files,
            domain=domain,
            as_of=as_of,
        )

    if result.get("manifest_id") is None:
        errors: list[Any] = result.get("errors") or []
        error: dict[str, Any] = (
            errors[0]
            if errors
            else {
                "code": "UNKNOWN",
                "message": "manifesto não persistido",
            }
        )
        fallback = write_fallback_manifest(
            project,
            error_code=str(error.get("code", "UNKNOWN")),
            error_message=str(error.get("message", "")),
            description=context.description,
            affected_files=context.affected_files,
            domain=domain,
            as_of=as_of,
        )

    decision = result.get("decision", "BLOCK")
    if json_output:
        print_json(result)
    else:
        render_decision(result, fallback_manifest=fallback)
    raise typer.Exit(1 if decision == "BLOCK" else 0)
