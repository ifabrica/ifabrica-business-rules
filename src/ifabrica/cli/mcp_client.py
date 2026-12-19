"""Cliente MCP síncrono usado pelo CLI `ifabrica` (transporte stdio)."""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import sys
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ifabrica.config import Settings, get_settings


class McpCallError(Exception):
    """Falha ao chamar uma ferramenta MCP (transporte ou erro padronizado da tool)."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


def parse_tool_error(text: str) -> tuple[str, str]:
    code, sep, message = (text or "").strip().partition(":")
    if sep and code and code == code.upper() and " " not in code and code.replace("_", "").isalnum():
        return code, message.strip()
    return "MCP_TOOL_ERROR", (text or "erro desconhecido na ferramenta MCP").strip()


def _extract_text(result: Any) -> str:
    parts: list[str] = []
    for item in getattr(result, "content", None) or []:
        text = getattr(item, "text", None)
        if text:
            parts.append(text)
    return "".join(parts)


def _server_params(settings: Settings) -> StdioServerParameters:
    env = {**os.environ}
    if settings.mcp_command:
        parts = shlex.split(settings.mcp_command)
        command, args = parts[0], parts[1:]
    else:
        command, args = sys.executable, ["-m", "ifabrica.mcp_server"]
    return StdioServerParameters(command=command, args=args, env=env, cwd=os.getcwd())


def call_tool(
    name: str,
    arguments: dict[str, Any],
    *,
    settings: Settings | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Invoca uma ferramenta do servidor MCP via stdio e retorna o objeto estruturado."""
    settings = settings or get_settings()
    params = _server_params(settings)

    async def _run() -> Any:
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            return await session.call_tool(name, arguments)

    try:
        result = asyncio.run(asyncio.wait_for(_run(), timeout=timeout or settings.mcp_client_timeout))
    except TimeoutError as exc:
        raise McpCallError("MCP_UNAVAILABLE", f"timeout ao chamar '{name}' via MCP") from exc
    except Exception as exc:  # grupos de exceção do anyio, subprocesso ausente etc.
        raise McpCallError("MCP_UNAVAILABLE", f"falha ao falar com o servidor MCP: {exc}") from exc

    is_error = getattr(result, "isError", None)
    if is_error is None:
        is_error = getattr(result, "is_error", False)
    if is_error:
        code, message = parse_tool_error(_extract_text(result))
        raise McpCallError(code, message)

    structured = getattr(result, "structuredContent", None)
    if structured is None:
        structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        return structured
    text = _extract_text(result)
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise McpCallError(
            "MCP_TOOL_ERROR", f"resposta não-JSON da ferramenta '{name}': {text[:200]}"
        ) from exc
    if not isinstance(parsed, dict):
        raise McpCallError("MCP_TOOL_ERROR", f"resposta inesperada da ferramenta '{name}'")
    return parsed
