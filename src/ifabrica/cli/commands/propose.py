"""Comando `ifabrica propose` — propõe uma regra ou nova versão via MCP."""

from __future__ import annotations

import json
from pathlib import Path

import typer
import yaml

from ifabrica.cli.mcp_client import McpCallError, call_tool
from ifabrica.cli.output import console, fail, print_json


def _load_file(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    try:
        data = json.loads(text) if path.suffix.lower() == ".json" else yaml.safe_load(text)
    except Exception as exc:
        fail(f"erro ao ler {path}: {exc}")
        raise
    if not isinstance(data, dict):
        fail(f"{path}: esperado um objeto YAML/JSON com rule_code, domain, natural_language e content")
    return data


def propose_cmd(
    rule_code: str = typer.Argument(..., help="Código da regra, ex.: FIN-REFUND-001."),
    from_file: Path = typer.Option(
        ..., "--from-file", "--file", "-f", help="YAML/JSON da regra (content, natural_language, ...)."
    ),
    domain: str | None = typer.Option(None, "--domain", help="Sobrescreve o domínio do arquivo."),
    justification: str | None = typer.Option(
        None, "--justification", "-j", help="Justificativa da proposta (humana)."
    ),
    source_ref: str | None = typer.Option(
        None, "--source-ref", help="Referência de origem (PR, ticket, commit)."
    ),
    json_output: bool = typer.Option(False, "--json", help="Saída JSON."),
) -> None:
    """Propõe uma nova regra ou versão; a ativação exige aprovação humana com token."""
    data = _load_file(from_file)
    payload = {
        "rule_code": rule_code,
        "domain": domain or data.get("domain"),
        "content": data.get("content"),
        "natural_language": data.get("natural_language"),
        "justification": justification or data.get("justification"),
        "source_ref": source_ref or data.get("source_ref"),
    }
    missing = [key for key, value in payload.items() if key != "source_ref" and not value]
    if missing:
        fail(f"campos obrigatórios ausentes: {', '.join(missing)}")
    try:
        result = call_tool("propor_regra", payload)
    except McpCallError as exc:
        fail(f"{exc.code}: {exc.message}")
        return
    if json_output:
        print_json(result)
        return
    console.print(
        f"[green]✓ Proposta registrada[/green] — {result.get('rule_code')} "
        f"v{result.get('version')} (status: {result.get('status')})"
    )
    console.print(f"  proposal_id:  {result.get('proposal_id')}")
    console.print(f"  content_hash: {result.get('content_hash')}")
    console.print(
        "\nPróximo passo (canal humano):\n"
        f"  ifabrica token issue --approver <nome>\n"
        f"  ifabrica approve {result.get('proposal_id')} --approver <nome> --token <TOKEN>"
    )
