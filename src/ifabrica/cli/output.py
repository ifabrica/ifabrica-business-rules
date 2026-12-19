"""Saída Rich e helpers do CLI (manifesto local de fallback, auditoria de bypass)."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel

from ifabrica.gate.common import GateContextError, run_git
from ifabrica.storage.postgres import insert_audit_standalone

console = Console()
error_console = Console(stderr=True)


def print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def fail(message: str, code: int = 1) -> None:
    error_console.print(f"[bold red]✗ ifabrica:[/bold red] {escape(message)}")
    raise SystemExit(code)


def git_actor(project: Path) -> str:
    try:
        name = run_git(project, "config", "user.name").strip()
    except GateContextError:
        name = ""
    return name or os.environ.get("USER") or os.environ.get("USERNAME") or "unknown"


def ifabrica_bypass_enabled() -> bool:
    return os.environ.get("IFABRICA_BYPASS", "").strip().lower() in {"1", "true", "yes"}


def audit_bypass(project: Path, *, actor: str, payload: dict[str, Any]) -> str:
    """Registra GATE_BYPASS_ATTEMPT no banco; se indisponível, em `.ifabrica/audit.log`."""
    if insert_audit_standalone(entity="gate", action="GATE_BYPASS_ATTEMPT", actor=actor, payload=payload):
        return "PostgreSQL (rule_audit_log)"
    try:
        audit_dir = project / ".ifabrica"
        audit_dir.mkdir(parents=True, exist_ok=True)
        log_path = audit_dir / "audit.log"
        record = {
            "occurred_at": datetime.now(UTC).isoformat(),
            "entity": "gate",
            "action": "GATE_BYPASS_ATTEMPT",
            "actor": actor,
            "payload": payload,
        }
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        return f"arquivo local ({log_path})"
    except OSError:
        return "nenhum (falha ao gravar auditoria)"


def write_fallback_manifest(
    project: Path,
    *,
    error_code: str,
    error_message: str,
    description: str,
    affected_files: list[str],
    domain: str | None,
    as_of: str | None,
) -> Path | None:
    """Grava manifesto local quando o manifesto não pôde ser persistido no banco."""
    manifest_id = str(uuid4())
    now = datetime.now(UTC).isoformat()
    data = {
        "id": manifest_id,
        "decision": "BLOCK",
        "persisted": False,
        "created_at": now,
        "error": {"code": error_code, "message": error_message},
        "query_hash": None,
        "context": {
            "kind": "validation",
            "description": description,
            "affected_files": affected_files,
            "domain": domain,
            "as_of": as_of,
        },
        "rules_used": [],
    }
    try:
        directory = project / ".ifabrica" / "manifests"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{manifest_id}.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        return path
    except OSError:
        return None


def video_rule_ref(entry: dict[str, Any]) -> str:
    code = entry.get("rule_code", "?")
    version = entry.get("version", "?")
    valid_from = str(entry.get("valid_from") or "")
    suffix = f", ativa desde {valid_from[:10]}" if valid_from else ""
    return f"{code} (v{version}{suffix})"


def render_entries(entries: list[dict[str, Any]], *, label: str, style: str) -> str:
    blocks: list[str] = []
    for entry in entries:
        lines = [
            f"[bold]{label}:[/bold]   [bold {style}]{escape(video_rule_ref(entry))}[/bold {style}]",
            f'Conteúdo:        "{escape(str(entry.get("natural_language", "")))}"',
            f"Motivo:          {escape(str(entry.get('reason', '')))}",
            f"Confiança:       {entry.get('confidence', '?')}",
            f"Hash:            {escape(str(entry.get('content_hash', '')))}",
        ]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def render_decision(result: dict[str, Any], *, fallback_manifest: Path | None = None) -> None:
    decision = result.get("decision", "BLOCK")
    violations = result.get("violations") or []
    warnings = result.get("warnings") or []
    manifest_id = result.get("manifest_id")
    errors = result.get("errors") or []

    if decision == "BLOCK":
        lines: list[str] = []
        if violations:
            lines.append(render_entries(violations, label="Regra violada", style="red"))
        if errors:
            for err in errors:
                lines.append(
                    f"[bold red]{escape(str(err.get('code', 'ERROR')))}[/bold red]: "
                    f"{escape(str(err.get('message', '')))}"
                )
        manifest_ref = manifest_id or (str(fallback_manifest) if fallback_manifest else "não persistido")
        lines.append(f"Manifest:        {escape(str(manifest_ref))}")
        first_code = violations[0].get("rule_code") if violations else None
        if first_code:
            lines.append(
                f"\nPara revisar a regra:  ifabrica historico {escape(first_code)}\n"
                f"Para propor mudança:   ifabrica propose {escape(first_code)} --from-file rule.yaml"
            )
        else:
            lines.append(
                "\nVerifique a conectividade com o PostgreSQL (`docker compose ps`) e tente novamente.\n"
                "Bypass explícito e auditado: IFABRICA_BYPASS=1 git commit ..."
            )
        console.print(
            Panel(
                "\n".join(lines),
                title="[bold red]✗ ifabrica: alteração bloqueada[/bold red]",
                border_style="red",
            )
        )
    elif decision == "WARN":
        lines = [render_entries(warnings, label="Aviso", style="yellow")]
        lines.append(f"Manifest:        {manifest_id}")
        lines.append("\nAlteração liberada com avisos (exit 0). Revise as regras citadas acima.")
        console.print(
            Panel(
                "\n".join(lines),
                title="[bold yellow]⚠ ifabrica: alteração liberada com avisos[/bold yellow]",
                border_style="yellow",
            )
        )
    else:
        evaluated = int(result.get("evaluated_rules") or 0)
        if evaluated > 0 or warnings:
            console.print(
                f"[green]✓ ifabrica: PASS[/green] — {evaluated} regra(s) candidata(s) avaliada(s), "
                f"nenhum conflito. Manifest: [dim]{escape(str(manifest_id))}[/dim]"
            )
        # Sem regras relacionadas: PASS silencioso.
