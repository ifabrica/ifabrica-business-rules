"""Validação de identificadores (rule_code, domain)."""

from __future__ import annotations

import re

from ifabrica.errors import ErrorCode, IfabricaError

RULE_CODE_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-[0-9]{3}$")
DOMAIN_RE = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")


def validate_rule_code(rule_code: str) -> str:
    value = (rule_code or "").strip()
    if not RULE_CODE_RE.match(value):
        raise IfabricaError(
            ErrorCode.INVALID_CONTENT,
            f"rule_code inválido: {rule_code!r} (esperado ex.: FIN-REFUND-001)",
        )
    return value


def validate_domain(domain: str) -> str:
    value = (domain or "").strip()
    if not DOMAIN_RE.match(value):
        raise IfabricaError(
            ErrorCode.INVALID_CONTENT,
            f"domain inválido: {domain!r} (minúsculas, 2-40 chars, ex.: financeiro)",
        )
    return value
