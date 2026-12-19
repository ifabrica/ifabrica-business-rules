"""Tool `historico_regra` — histórico completo de versões de uma regra."""

from __future__ import annotations

from typing import Any

from ifabrica.config import Settings, get_settings
from ifabrica.errors import ErrorCode, IfabricaError
from ifabrica.storage.postgres import connect, fetch_rule, list_rule_versions


def historico_regra(
    *,
    rule_code: str,
    from_: str | None = None,
    to: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Lista versões da regra; `from`/`to` filtram por sobreposição com a janela de vigência."""
    settings = settings or get_settings()
    code = (rule_code or "").strip()
    with connect(settings, readonly=True) as conn:
        rule = fetch_rule(conn, code)
        if rule is None:
            raise IfabricaError(ErrorCode.RULE_NOT_FOUND, f"regra não encontrada: {rule_code}")
        versions = list_rule_versions(conn, code, from_, to)
    return {"rule_code": code, "domain": rule["domain"], "versions": versions}
