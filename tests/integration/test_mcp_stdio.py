"""Integração: servidor MCP em stdio (cliente oficial) e CLI como cliente MCP."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from ifabrica.cli.mcp_client import McpCallError, call_tool
from ifabrica.config import Settings


def test_consultar_regras_over_stdio(live_env: Settings) -> None:
    result = call_tool("consultar_regras", {"query": "reembolso", "limit": 5}, settings=live_env)
    rules = result["rules"]
    assert rules
    refund = next(rule for rule in rules if rule["code"] == "FIN-REFUND-001")
    assert refund["version"] == 3
    assert len(refund["content_hash"]) == 64
    assert result["manifest_id"]
    assert result["embedding_unavailable"] is True


def test_validar_alteracao_over_stdio_matches_contract(live_env: Settings) -> None:
    blocked = call_tool(
        "validar_alteracao",
        {
            "description": "reembolso automatico de R$ 800 sem aprovacao",
            "affected_files": ["src/refunds.py"],
        },
        settings=live_env,
    )
    assert blocked["decision"] == "BLOCK"
    assert blocked["violations"][0]["rule_code"] == "FIN-REFUND-001"
    assert blocked["manifest_id"]

    passed = call_tool(
        "validar_alteracao",
        {"description": "reembolso de R$ 800 com aprovacao de gerente"},
        settings=live_env,
    )
    assert passed["decision"] == "PASS"


def test_tool_error_codes_survive_stdio(live_env: Settings) -> None:
    with pytest.raises(McpCallError) as exc:
        call_tool("historico_regra", {"rule_code": "NOPE-001"}, settings=live_env)
    assert exc.value.code == "RULE_NOT_FOUND"

    with pytest.raises(McpCallError) as exc:
        call_tool(
            "aprovar_regra",
            {
                "proposal_id": "00000000-0000-0000-0000-000000000000",
                "approver": "alice",
                "token": "invalido",
            },
            settings=live_env,
        )
    assert exc.value.code == "PROPOSAL_NOT_FOUND"


def test_tool_catalog_has_eight_tools(live_env: Settings) -> None:
    import asyncio

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable, args=["-m", "ifabrica.mcp_server"], env={**os.environ}
    )

    async def _list() -> list[str]:
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            return sorted(tool.name for tool in tools.tools)

    names = asyncio.run(_list())
    assert names == sorted(
        [
            "aprovar_regra",
            "consultar_regras",
            "diff_regras",
            "historico_regra",
            "impacto_regra",
            "propor_regra",
            "rejeitar_regra",
            "validar_alteracao",
        ]
    )


def test_cli_consultar_regras_returns_results_via_mcp(live_env: Settings) -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "ifabrica.cli.main", "consultar_regras", "--query", "reembolso"],
        capture_output=True,
        text=True,
        env=os.environ.copy(),
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr
    assert "FIN-REFUND-001" in completed.stdout
    assert "v3" in completed.stdout
    assert "manifest" in completed.stdout.lower()

    as_json = subprocess.run(
        [
            sys.executable,
            "-m",
            "ifabrica.cli.main",
            "consultar_regras",
            "--query",
            "frete grátis",
            "--json",
        ],
        capture_output=True,
        text=True,
        env=os.environ.copy(),
        timeout=120,
    )
    assert as_json.returncode == 0, as_json.stderr
    payload = json.loads(as_json.stdout)
    assert any(rule["code"] == "SHIP-FREE-001" for rule in payload["rules"])


def test_cli_historico(live_env: Settings) -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "ifabrica.cli.main", "historico", "FIN-REFUND-001", "--json"],
        capture_output=True,
        text=True,
        env=os.environ.copy(),
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert [version["version"] for version in payload["versions"]] == [1, 2, 3]
